# Entity History Migrator — Developer Guide

**Source candidate:** 0.9.5.19 · **Updated:** 2026-12-24

Technical reference for the current source, architectural constraints and planned design. [ROADMAP](../ROADMAP.md) owns milestone status; [TESTS](../TESTS.md) owns evidence; [CONTRIBUTING](../CONTRIBUTING.md) owns development policy. The three parts below distinguish implemented behavior, architectural rules and planned or open work.

## Current Architecture

This part describes the implemented 0.9.5.19 source. Design constraints and future behavior are documented separately below.

### Architecture

EHM contains two Home Assistant devices/modules: Migrator and Orphanic, with a shared backend.

```mermaid
flowchart TD
    EHM[Entity History Migrator]
    EHM --> M[MigratorManager: history ownership management]
    EHM --> O[Orphanic: orphaned history detection]
    M --- T[Timeline]
    M --- MC[Monitoring coverage]
    MC --- T
    M --> J[Journal: persistent work queue]
    M --- L[Ledger logic]
    M --- OW[Ownership]
    M --- R[Migrator Repairs]
    O --- S[Scanner]
    O --- C[Scan cache]
    O --- I[Ignore List]
    O --- OR[Orphanic Repairs]
    J --> W[Worker: history operation execution]
    W --> J
    W --> B[History Backend]
    S --> B
    B --> DB[(InfluxDB)]
    DB --- H[Entity history]
    DB --- LM[Ledger metadata]
```

Orphanic scans the backend independently of Worker. Shared Worker execution for Orphanic deletion is planned for 0.10.x.

### Source layout

Paths below are relative to `custom_components/entity_history_migrator/`. Modules are grouped by their actual source locations; behavior is documented in the corresponding sections.

```text
entity_history_migrator/
├── __init__.py
├── config_flow.py
├── const.py, enums.py, manifest.json
├── worker.py
├── helpers.py, entity_navigation.py
├── repairs.py
├── sensor.py, button.py, binary_sensor.py
├── migrator/
│   ├── manager.py
│   ├── eventor.py
│   ├── timeline.py
│   ├── monitoring.py
│   ├── journal.py
│   ├── ledger.py
│   ├── segment_model.py
│   ├── ownership.py
│   ├── repairs.py
│   └── status.py
├── orphanic/
│   ├── manager.py
│   └── repairs.py
├── backends/
│   ├── __init__.py
│   ├── base.py
│   └── influxdb_flux.py
├── diagnostics.py, diagnostics_tests.py, diagnostics_e2e.py
├── storage_reset.py
├── trace.py, services.yaml
├── strings.json, translations/en.json
└── brand/
```

Package marker files are omitted where they contain no component logic. Worker is at integration root and currently executes Migrator work only; Orphanic Scanner is independent.

### Integration and shared infrastructure

Home Assistant entry points and shared execution helpers reside at the integration root.

#### Integration lifecycle and Registry Listener

`__init__.py` listens for Entity Registry create, update and remove events. It maintains a RAM cache of Entity ID → stable Registry Entry ID so deletion can be recorded after the entry disappears. Lifecycle notifications are captured with event-time snapshots and processed serially in delivery order.

The Listener serializes Create, Rename, Delete and Restore in capture order. It awaits the corresponding Eventor registration method for each change. Registration neither calls the Manager nor interprets previous work. Monitoring and Baseline observations remain Timeline-only. The same registration method accepts estimated lifecycle events discovered during setup.

Startup snapshots current active Registry entries through HA interfaces and batches Baseline events for identities absent from Timeline. A listener captures entry snapshots and buffers notifications during reconciliation. Known identities missing from the snapshot or using a different alias are recorded with explicitly estimated observation boundaries; no dependency on deleted Registry entries or direct reading of HA internal files. Global monitoring coverage delimits the gaps even if the alias appears unchanged. Intermediate aliases cannot be reconstructed. Failed lifecycle processing invalidates coverage and pauses new Worker jobs and scans until reload.

Cached Orphanic results are invalidated on Registry change. Scanning stays blocked through deferred lifecycle processing. Rename work retains the normal migration gate. Setup and unload live in `__init__.py`.

#### Eventor

`migrator/eventor.py` owns one EntityTimeline and one ProcessingJournal per config entry. The runtime exposes only `eventor` for both stores. Sensors, diagnostics, Repairs, Manager, Worker and MonitoringCoverage use that instance. Before setup, the reset coordinator uses the public `eventor.storage` interface in its executor for Timeline and Journal versions, inspection, migration evidence, verified export and removal. Shared HA Store snapshots live in `storage_snapshot.py`. The coordinator owns scope, confirmation, fingerprint checks, backup sequencing and Ledger handling.

A2 exposes JournalEntry, TimelineEvent, DeletionRequest and ProcessingRequest through Eventor. `async_get_active_requests()` returns detached event/job pairs in Journal order, including stale active revisions for supersession. This query does not claim work. `async_get_entity_requests()` joins by lifecycle IDs, retaining completed plans and rows without a registry ID. Single request lookup returns None on a miss. Startup uses latest events, event IDs, counts and a Timeline-only freshness check so missing Timeline evidence remains detectable. Consumers never need full Journal or Timeline copies. The JSON stores still reside in memory and Journal selection still scans rows. Future persistent queries must run outside the HA event loop.

`Eventor.async_load()` loads both stores without reconciling. Setup checks the clean-start conditions and verifies Ledger identity before calling `eventor.async_reconcile()`. The existing Journal recovery routine runs under its own lock. Startup deletion handling remains in Manager.

The Listener serializes calls to `async_record_creation`, `async_record_rename`, `async_record_delete` and `async_record_restore`. A live creation can resolve to Restore or a duplicate. Only a persisted lifecycle fact reaches Journal registration. The two saves are independent. If the second fails, reload reconciles the missing request from the saved fact. `async_record_baselines` and monitoring records never enqueue requests.

Eventor joins immutable status fields with the Timeline index for current revisions, claims, conflicts, summaries and scan gating. It returns detached records and counts. During phase 1, Journal still performs atomic admission, retry scheduling and state transitions with the existing checks. No extra lock or background task is introduced.

#### Configuration and HA platforms

- `config_flow.py`: single-instance setup, linked InfluxDB v2 entry, settings and Orphanic Ignore List navigation.
- `manifest.json`: authoritative integration version and dependency declaration; `const.py`: runtime constants and storage identifiers. `VERSION` is derived from the neighboring manifest once when the module is imported. TraceLog and diagnostics reuse it; packaging reads the manifest. Schema versions remain independent.
- `sensor.py`, `button.py`, `binary_sensor.py`: diagnostic entities for Migrator and Orphanic, including Scan, Clear Scan and Blocked by Migrator.
- `repairs.py`: HA Repairs entry point dispatches to Migrator conflict/deletion flows or Orphanic.
- `strings.json`, `translations/en.json`: English UI text. See [CONTRIBUTING](../CONTRIBUTING.md#7-repairs-text-and-translations) for translation rules.

#### Migrator Manager and Worker

**Locations:** `migrator/manager.py` and `worker.py`

```mermaid
flowchart TD
    L[Registry Listener] -->|Register event| J[Eventor]
    J <--> TL[Timeline]
    J <--> Q[Journal]
    J -->|Claim eligible request| M[MigratorManager]
    W[Worker] -->|Claim approved plan| J
    W -->|Execution result| J
    W --> B[HistoryBackend]
```

Journal is the authoritative persistent queue, including approval, immutable write scope and operation identity. MigratorManager independently claims analysis requests and publishes classified findings. Worker independently claims approved writes and queued deletion decisions, validates, executes and verifies the plan, and records the outcome through Journal and Ledger. Both are tracked HA background tasks.

The Manager uses `async_run()`, `async_reconcile_deletions()` and `blocking_reason(registry_changes_in_progress)`. Its existing polling loop claims the first eligible request under the shared history lock. Create requires no history work. Delete prepares ownership metadata and an optional Repair. Restore checks the paired deletion. Only Rename uses the settling delay, analysis retries and existing classification. Delete handling reuses the lock held by the Manager. No additional polling task or timer is required.

Worker entry point is `async_worker(...)`. The existing execution functions `async_execute_claimed_write(...)` and `async_execute_deletion(..., instruction)` retain the approved operation validation. The latter runs under the Worker's shared history lock and propagates errors to the unchanged deletion decision outcome handler now located in Worker. Neither chooses a conflict resolution. Shared claim/Registry checks reside in helpers. Worker priority:

1. Approved archival.
2. Approved removal of conflicting history.
3. Automatic migration in Ready state.
4. Approved resolution of deleted entity history.
Manager admits analysis under the shared history lock only when no currently executable write or queued deletion decision takes precedence. The read-only Journal admission check reuses the actual write candidate predicate. This preserves existing priority at admission, not a globally atomic scheduling snapshot: newly approved work during analysis waits and is revalidated. Merge is disabled in UI, admission and execution for this candidate.

Shared interface enums live in `enums.py`. `RepairDecision` represents Migrator user choices (`KEEP`, `DELETE`, `ARCHIVE`, `IGNORE`, `MERGE`); each Repair accepts only its supported subset. Conflict decisions still map to the existing Journal resolution statuses at the Repair boundary; future centralized decision policies remain deferred. `WorkerInstruction` represents admitted execution: `MIGRATE` (`ready`), `DELETE_CONFLICT_AND_MIGRATE` (`delete`), `ARCHIVE_AND_MIGRATE` (`custom_target`), `KEEP_HISTORY` (`keep`), `DELETE_HISTORY` (`delete_history`, runtime-only), and disabled `MERGE` (`merge`). The existing `DeletionRequest.decision` remains a plain `keep` or `delete` value; Worker maps that approved decision to a separate instruction and validates the pair before invoking Ledger execution. `JournalEntry.write_operation` remains the original plain string, with context-specific admission and restart recovery. JournalStatus is a shared StrEnum with the same 15 persisted strings. Deletion requests retain their own status vocabulary. Invalid stored deletion decisions block Journal load; invalid interrupted migration instructions retain the failed outcome. Manager and Worker share `OwnershipTimelineError` from `migrator/ownership.py`; Timeline storage and failure handling are unchanged. Standard HA engine logger categories are `.engine.manager` and `.engine.worker`; Registry logging and TraceLog retain their existing categories and formats.

Timeline publishes its per-owner index in timestamp order. Restore lookup checks the immediate successor in that index. Grouped results remain detached. Eventor.status_counts returns copies of two small counters for current Rename revisions and retained history. Publication of a Journal snapshot invalidates them, as does a change to the in-memory Timeline revision token. Sensors and the Orphanic gate reuse these counts. HA issues and deletion decisions are still checked live.

Idle poll: 5 s; inter-job delay: 1 s; rename settling delay: 0–3600 s (default 60).

See [Migrator](#migrator) for analysis and write rules. Orphanic deletion is not yet a Worker job.

#### Synchronization and shared helpers

MigratorManager, Worker, startup reconciliation and Repairs share a reload-stable `history_lock` for history operations, including verification and Ledger writes. Executor mutations drain before lock release on cancellation. Timeline and Journal have separate locks; lifecycle recording can continue during history work. `worker_lock` and `manager_lock` independently protect their processing loops across reloads. Both tasks are cancelled and drained after stopping monitoring and before removing integration data on successful unload; failed platform unload leaves them running. No history lock is held during idle polling. This does not protect against external writers or replace crash recovery.

`helpers.py` provides `async_history_operation()`, `async_run_write()`, `unit_classes()` and `format_timestamp()`. The history operation and executor helpers enforce the synchronization described above; unit and timestamp helpers centralize HA-specific formatting and compatibility checks.

#### Entity selection and navigation

`entity_navigation.py` provides `EntityPrefixNavigator`, `EntitySelectionFlow` and `entity_options()`. Orphanic Repairs and Ignore List configuration share domain/prefix grouping, selection snapshots, Select All, Back and submission validation. Concrete actions remain in their own flows. See [Orphanic Repairs and navigation](#orphanic-repairs-and-navigation).

#### 0.9.4 — Shared Journal and storage schema validation

The existing Journal includes `module` identification; Orphanic does not use it to execute deletion jobs yet. No additional persistent file. `storage_reset.py` performs preflight admission and provides the native Reset Repair.

Preflight checks persistent schemas before Store loading, listener setup or Worker/Orphanic activation. An older incompatible schema with an admitted reset scope produces a fixable Repair; newer versions or invalid/unsafe scopes produce a blocked Repair without reset. The normative compatibility policy is in [CONTRIBUTING](../CONTRIBUTING.md#development-storage-compatibility-policy). Current formats are:

| Store | Required schema | Encoding |
|---|---:|---|
| Timeline | 1 | HA Store envelope `version` |
| Journal | 5 | HA Store envelope `version` and `timeline-processing-v5` lifecycle payload |
| Monitoring | 1 | HA Store envelope `version` |
| Orphanic | 1 | HA Store envelope `version` |
| Ledger | 2 | Initialization field `initialized` |

Using HA's existing integer version avoids adding redundant fields to local stores and preserves compatible data. Each required version is a separate constant in const.py. Compare exact versions: older is incompatible, newer is blocked without reset (downgrade is unsupported). Missing or corrupt ownership evidence does not authorize reset. Inspect raw local envelopes before HA Store loading; legacy Ledger marker inspection is only for reset detection, not a legacy loader.

For incompatible Timeline, Journal or Ledger, review a coordinated reset of Timeline, Journal, Monitoring and active Ledger. Incompatible Monitoring alone can be reset conservatively (recover a session from Timeline facts); Orphanic alone is independent. A compatible Orphanic Ignore List is preserved. Standard Reset rejects unresolved operations. Advanced Reset is available only for identifiable failed, migrating or superseded writes with a unique matching Timeline rename and no pending deletion requests. Review the affected aliases, operation IDs, database and scope, then acknowledge the risk and select Submit for immediate backup and reset. Closing the form before submission cancels the review. Consent is transient and bound to the reviewed plan. Only matching migration starts (registry entry, Timeline event and operation) may lack completion. No Ledger start is also possible after a pre-write refusal. Orphan steps, conflicting identities, pending deletions and unrelated unresolved operations still block reset. This abandons the reviewed work without declaring a successful migration. Partial history changes may remain. The backup manifest records the abandoned identities. The flow is available when setup fails and uses an explicit confirmation, not a loaded Worker. Revalidate exact local bytes, scope, target identity and Ledger export; back up all affected metadata under `/config/ehm_metadata_backups/<timestamp-uuid>/` (original JSON files, annotated CSV Ledger export, manifest), sync and read back before deletion. Delete the exact instance measurement only, verify absence, then remove affected local files and reload. No entity history, HA instance ID or other instance/archived Ledgers are reset. The old ownership evidence is no longer active after a cohort reset; pre-baseline data is Unknown. Partial reset or failed reload requires manual review/restoration from matching backups. The CSV is an export, not an automated restore workflow; retain the independent full DB backup. Concurrent external writes cannot be made atomic with the reset. See TESTS for reset coverage and remaining runtime acceptance checks.

### Migrator

`migrator/` contains lifecycle storage, ownership evaluation, Ledger logic, Repairs and status projections. Registry Listener and Worker execute the workflows from the integration root.

#### Timeline

**Location:** `migrator/timeline.py`  
**Storage:** `.storage/entity_history_migrator.timeline`

Append-only lifecycle events (Create, Rename, Delete, Restore) and Baseline observations. Stores identity, alias and time boundaries, not processing state or physical data movement. A Baseline starts at observation time, never claims earlier history and is added only once for a previously unknown active identity. Estimated rename/delete boundaries use recorded coverage to retain Known prefixes; a reconciled Restore starts conservatively at observation time. The clean-start format requires Baseline or Create as the first lifecycle fact. No legacy normalization or redundant ownership_start/Rename fields; closed intervals without observed monitoring coverage are Unknown. A derived RAM index accelerates identity lookup; batch and individual saves publish the in-memory state only after successful storage save.

Example:

| Time | Registry ID | Event | Entity ID |
|---|---|---|---|
| 09:00 | A | Create | `sensor.aaa` |
| 10:00 | A | Rename | `sensor.aaa` → `sensor.bbb` |
| 11:00 | A | Delete | `sensor.bbb` |
| 12:00 | A | Restore | `sensor.bbb` |
| 13:00 | A | Rename | `sensor.bbb` → `sensor.ccc` |

Migration does not rewrite lifecycle events.

#### Monitoring coverage

**Location:** `migrator/monitoring.py`  
**Storage:** `.storage/entity_history_migrator.monitoring` (version 1; current session ID, `running`, `last_seen`)

Global `monitoring_start` and `monitoring_stop` facts reside in the append-only Timeline but are excluded from entity lifecycle grouping and rename revisions. One session starts at the Registry snapshot/listener boundary and ends when the listener is detached and queued lifecycle events have drained. A small independent Store is overwritten every 60 seconds only when the capture queue is empty and monitoring is healthy. Heartbeats never rewrite Timeline and do not write to InfluxDB. Pending processing (including DB metadata work) can conservatively delay checkpoints.

An interrupted session is closed on next startup at its matching durable `last_seen` or later durably recorded session-tagged lifecycle fact, whichever is later. Missing/mismatched watermark cannot extend the session beyond recorded facts. Failed event processing or storage invalidates coverage; no further checkpoint or new Worker job is admitted until reload. In-flight external operations are not cancelled atomically. UTC clock continuity and HA's event delivery remain assumptions; this is not proof of database content.

Coverage is attached only to detached lifecycle analysis snapshots, not duplicated in persisted per-entity facts. Global gaps are available even if Registry alias is unchanged after reload.

#### Journal

**Location:** `migrator/journal.py`  
**Storage:** `.storage/entity_history_migrator.journal`

Each lifecycle event starts with one `JournalEntry` containing `timeline_event_id`, `module=migrator`, `status=pending`, `attempts=0` and `last_error=null`. Duplicate registration returns a detached snapshot without another save. Timeline supplies the event by ID. Rename claim adds the current execution context for existing consumers. An eligible Rename must be the identity's latest lifecycle event, even after a same-alias Restore. Older active work is superseded during processing or recovery.

On startup, reconcile missing requests in Timeline order before admitting work. Reject duplicate IDs, mismatched facts and inconsistent operation evidence. Requeue interrupted analysis and retain the existing interrupted write recovery rules. The setup deletion sweep covers historical Delete and Restore events before buffered live notifications are released. It acknowledges these requests and no-op Creates in one batch. Failed deletion metadata reconciliation is recorded and retried at setup. A lifecycle acknowledgement never authorizes a history write. Keep/Delete approvals remain separate in `deletion_requests`.

| Status | Meaning |
|---|---|
| `pending` | Awaiting Manager claim |
| `handled` | Create, Delete or Restore handling finished independently of any Repair decision |
| `analyzing` | Manager processing in progress |
| `ready` | Ready for automatic migration |
| `conflict` | Awaiting a user decision |
| `approved_merge` | Disabled; no Merge admission or execution |
| `approved_delete` | Approved Delete |
| `approved_custom_target` | Approved archival |
| `migrating` | Database operation in progress |
| `completed` | Operation completed |
| `no_source` | Nothing to migrate (within the current analysis scope) |
| `ignored` | Conflict ignored |
| `superseded` | Superseded by a newer revision |
| `retry` | Awaiting another analysis attempt |
| `failed` | Processing failed |

Journal primarily controls Worker processing and restart recovery. Schema `timeline-processing-v5` retains operation UUIDs and stores the approved whole-segment IDs and revisions. The same operation UUID is used by database evidence. Failed writes are not automatically retried; interrupted active writes can resume only verified steps. Deletion requests remain keyed by storage identity/event ID; resubmissions preserve admitted approvals. A lost Journal cannot authorize a different operation over an existing pending deletion marker. In dev.4, the Journal stages mutations, uses HA Store atomic replacement with actual on-disk envelope readback, drains save cancellation under its lock, then publishes the new snapshot. A failed or unverified save blocks further changes and Worker/Orphanic admission until reload. This verifies the saved file, not power-loss durability. Stale deletion approval can be discarded for a fresh review only if no operation evidence and no decision marker exist; interrupted approvals remain unchanged. Deterministic Ledger recovery blockers are permanent failures rather than transient retries. Recovery across a changed lifecycle after a partial migration still requires manual intervention.

Monitoring gap candidates remain unchecked, and Unknown adoption is not enabled. Setup verifies the instance Ledger; its name is not a unique bucket-generation binding. Full storage mismatch handling remains open.

#### Ledger

**Location:** `migrator/ledger.py`, pure rules in `migrator/segment_model.py`  
**Storage:** InfluxDB, measurement `_ehm_ledger_{ha_instance_id}`

The active model implements [whole-segment identity and revision rules](#094--ledger-ownership-transfer). `SegmentSnapshot` is the pure snapshot model; backend `LedgerEntry` represents persisted rows with `start`/`stop` keys mapped to `segment_start`/`segment_stop` Influx tags. It is not the discontinued OA response model.

Initialization uses `record_type=initialization`, integer field `initialized=2`. Segment snapshots use `record_type=segment`; operation and deletion markers use `record_type=marker` and a separate marker tag. Segment revisions are decimal-string Influx tags decoded to integers. Lookups by owner, physical alias, original alias, segment ID and operation ID are supported. Full revision reads are batched in groups of up to 50 UUIDs. Ledger is passive, with no background task. The current materialization path reloads owner rows once after newly recorded observations, not after each one. The writer and reset admission match current-format owner, event, action and operation evidence and reject ambiguous claims. Legacy marker inspection is restricted to reset admission.

The current engine records proven, nonempty closed intervals when relevant work needs them. Explicit legacy Archive/Delete of untracked conflicts records an archived/deleted segment with owner `unknown`; ownership adoption and transfer are not active. See [automatic migration](#automatic-migration) and [ownership analysis and decision rules](#095--ownership-analysis-and-decision-rules).

#### Ownership and entity identity

`migrator/ownership.py` derives alias intervals from lifecycle events and monitoring coverage. It is computational logic, not a store or task. The existing `OwnershipInterval`, `UnknownInterval` and `HistoryScope` describe evidence and candidate scopes. `monitoring_gap_checks()` produces unchecked Unknown scopes with unqueried counts (`None`); Ledger's `physical_ledger_scopes()` describes candidate Known, Foreign and Unknown claims using nonzero recorded Ledger counts without querying actual physical counts. Worker does not consume a unified cross-identity OA; it derives one identity's closed intervals and resolves its Ledger locations. `SegmentSnapshot` is separate from these candidate types. The future response model remains open.

`registry_entry_id` identifies an entity; Entity ID is a time-dependent alias. Rename changes the alias, not the identity.

The model attributes an alias to an identity over a time interval. The first Baseline/Create observation and recorded monitoring coverage delimit proven history; no epoch fallback.

```text
Registry Entry ID A

08:00         10:00         11:00         12:00         13:00
  |-------------|-------------|-------------|-------------|------> time
  | sensor.aaa  | sensor.bbb  |     gap     | sensor.bbb  | sensor.ccc
  |             |             |             |             |
             Rename        Delete        Restore        Rename
```

| Interval | Alias of identity A |
|---|---|
| [08:00, 10:00) | `sensor.aaa` |
| [10:00, 11:00) | `sensor.bbb` |
| [11:00, 12:00) | No ownership by identity A |
| [12:00, 13:00) | `sensor.bbb` |
| From 13:00 | `sensor.ccc` |

Intervals are half-open `[start, stop)`; observed Delete–Restore gaps are unowned. Unknown gaps remain separate from Known intervals. For a missed Rename, query candidates in the final gap include both endpoint aliases; further intermediate aliases may be undiscoverable. A missed Delete retains its Known prefix and leaves the gap Unknown. After an unchanged alias across reload, the next closed interval is split by coverage as well. Open intervals have no stop until closed.

#### Automatic migration

MigratorManager derives Known closed intervals for the current identity and resolves physical locations through Ledger. It skips removed segments and treats segments already stored under the target alias as trusted. Unknown candidates are logged as `UNKNOWN WINDOW action=deferred` and stored in Journal; no Unknown source record queries or revised ownership Conflict Repair are enabled in the current baseline. Persisted write windows must match a derived Known interval and may not expand their approved scope. Missing write plans are rejected rather than reconstructed.

| Analysis result | Decision |
|---|---|
| Unknown target records in any checked window | Conflict (even with zero source records in that window) |
| Source records, no detected conflict | Ready |
| No source records or detected conflicts | No source |

Ready, existing conflict Delete and Archive share one whole-segment writer. Persist the plan and operation ID before writes; record the operation start, successful copy-count verification and deletion intent before deleting, verify the remaining counts, then append planned snapshots and completion evidence. On restart reuse the plan and IDs. A copied target without durable verification evidence stops recovery without deleting the source. Counts do not establish value, field or tag equality, absence of point collisions, or protection against external writers.

The Flux COPY changes `domain` and `entity_id` and leaves timestamps and measurements unchanged. Since 0.9.3 it uses [Flux default tag inference](https://docs.influxdata.com/flux/v0/stdlib/influxdata/influxdb/to/) rather than explicitly limiting tags to those two columns. This is a source-level correction, not proof of actual preservation. The separate `scripts/test_influxdb_copy.py` checks full field-record content, nanosecond timestamps, tag sets, multiple measurements, duplicate-series separation, idempotent COPY and bounded DELETE in an explicitly confirmed empty disposable bucket. It is not run by setup; the development CI now runs it against a disposable InfluxDB 2.7 service and checks actual Ledger persistence. See TESTS for results. Existing Worker verification is still count-based; full per-operation content verification remains open ([Issue #5](https://github.com/Combinatix/entity-history-migrator/issues/5)). DELETE selects physical ID and time range.

#### Migrator Repairs and conflicts

`migrator/repairs.py` implements native HA conflict and deletion flows. It displays analyzed field/measurement counts, units, actions and history details, and records approved decisions in Journal. First/Last seen values come from separate full-alias history-bounds queries cached per Repair flow (displayed with second precision); they are not the approved migration or deletion time windows. Exact affected ranges remain in the Journal plan. Worker executes history writes; deletion-plan preparation may also write Ledger metadata under the history lock.

Current actions:

| Action | Behavior |
|---|---|
| Merge | Disabled in the current build |
| Delete | Remove conflicting target history and migrate source history |
| Rename historical data | Archive conflicting history and migrate source history |
| Ignore | Leave both histories unchanged and close the current conflict |

Merge is disabled at UI, Journal and Worker boundaries. Future unit-compatibility and non-overlap rules are defined in the deferred ownership design. The old Delete/Archive policy is limited to untracked conflicting history and refuses intersections with other tracked segments.

**Limitation ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)):** analysis checks closed windows for the current identity, not all history under the target alias. Foreign or unknown records outside those windows can go undetected. The new ownership decision workflow is not enabled, although the writer rejects overlaps with protected Ledger segments.

**Known runtime limitation (EH-072; reproduced on the earlier engine, retained in this baseline):** the legacy analysis counts target records as `unknown_target_records` without resolving effective foreign Ledger ownership. The approved plan includes the source UUID and a new conflict UUID, not the existing foreign segment UUID. `worker.py::_async_build_write_plan` calls `migrator/ledger.py::assert_exclusive_scope` before operation-start evidence or physical writes, so Archive (and by the shared guard, Delete) cannot clear tracked foreign history. The owner reproduced the Archive rejection after Delete + Keep and reuse of the alias by another entity. The Repair opened correctly; actual Archive was blocked with `Write intersects a protected Ledger segment`. Do not weaken the protection. The agreed 0.9.5 design must resolve target ownership and use explicitly approved whole-segment operations, retain known provenance, and reanalyze between target resolution and source migration. Handle failed old-policy plans without treating them as approval for a changed scope. See [TESTS](../TESTS.md#094-dev3--conflict-repair-hotfix-acceptance) for runtime evidence and remaining tests.

Archive rechecks the proposed ID against Registry and State Machine before archive writes and target deletion. External changes during database calls are not atomically blocked.

#### Entity Deletion

Deletion closes the current interval and migration revision. The listener records metadata; it does not delete history. If enabled (off by default), a Deletion Repair offers Keep historical data or Delete historical data. Delete targets tracked ownership intervals before the deletion event, not all history under an alias. Unknown and archived history must remain untouched. The ownership model's limitations still apply.

#### Entity Restoration

A return of the same Registry Entry ID opens a new interval. The corresponding unapproved Deletion Repair closes automatically only when the exact Delete–Restore pair exists, no admitted Journal request remains and Ledger confirms no pending decision. A completed decision is final; a leftover issue may close. Queued, review, failed or interrupted decisions remain actionable. If Ledger cannot be read, retain the Repair.

Respect already admitted approvals within their pre-deletion scope; restoration must not delete new history. Stale confirmation cannot admit a new decision after restoration.

#### Migrator status and scan gate

Diagnostics in `migrator/status.py` count revisions, not windows: Queued and Failed count current revisions; Completed and Skipped count retained terminal entries (Skipped = ignored + no_source). Queued excludes unresolved conflicts.

`migrator/status.py::blocking_reason()` evaluates current migration states, open Migrator Repairs and storage-scoped deletion requests; `MigratorManager.blocking_reason()` also blocks scans during lifecycle processing or unreliable monitoring. See [Manual scan and Recheck again](#manual-scan-and-recheck-again).

### Orphanic

`orphanic/` owns the independent, read-only Scanner, RAM inventory, persistent Ignore List and Repairs. This section supersedes the original per-issue Recheck proposal.

#### Scanner and orphan definition

`orphanic/manager.py`

An orphan is a stored physical Entity ID absent from both Entity Registry (including disabled entities) and State Machine. The Ignore List filters active findings; it does not change classification. Absence is a snapshot observation, not proof of deletion or ownership.

The independent Scanner calls `HistoryBackend.list_physical_history()`, not Worker, Timeline, Journal or Ledger. The Flux backend inventories nonempty `domain`/`entity_id` pairs from the Unix epoch, returning field-record counts and first/last sample timestamps. Incomplete results fail the scan. No history or Ledger writes.

#### Manual scan and Recheck again

- **Scan** on the Orphanic device or **Recheck again** in Repairs requests a full background inventory. No startup or periodic scan; no overlapping scans.
- Check **Blocked by Migrator** before querying and before publishing: unfinished, conflicting or failed current migrations; open Migrator Repairs; queued/review/failed deletion requests for this storage identity; lifecycle processing in progress.
- Compare inventory against live Registry and State Machine after the query. Publish only results from the current scan generation when the gate permits.
- Failed or blocked scans retain prior confirmed findings unless independently invalidated. No automatic retry.
- Maintain one aggregated Repair while active findings exist. A successful empty scan, Clear Scan, selection clearing or ignoring the last active items removes the issue without deleting data.

#### Session-local inventory and Ignore List

- Findings and last successful scan are RAM-only. Reload/restart starts unscanned, with no Orphanic Repair; Orphaned entities and Last scan are unknown.
- HA Store `entity_history_migrator.orphanic` (version 1) persists only Ignore List and backend storage identity. Load only a matching identity (hash of URL, organization and bucket). Ignore legacy cache fields.
- **Clear Scan:** clear inventory, timestamp, transient blocked/error status and issue; retain ignored IDs and history.
- **Clear selected until next scan:** remove selected active cached IDs; retain timestamp, other findings, ignored IDs and history. Reject stale selections or a running scan.
- Registry create/remove/rename invalidates results; ordinary metadata changes do not. Generation token and state lock reject stale in-flight results. Cache clearing does not request another scan.
- **Add to Ignore List:** persist selected active IDs; rollback on save failure. **Remove from Ignore List:** persist removal, update active findings and request a scan subject to gate/availability. Ignore is a detector filter, not an ownership decision.

Scan status reports scanning, blocked, error, complete or not_scanned. Blocked reflects the last refused/discarded request; the separate Blocked by Migrator diagnostic reports the current gate.

#### Orphanic Repairs and navigation

`orphanic/repairs.py` and `config_flow.py`

Orphanic diagnostics: Orphaned entities, Ignored entities, Last scan, Scan status, Scan, Clear Scan, Blocked by Migrator (reason).

- One **Orphanic — Resolve orphaned entity history** issue for active nonignored IDs.
- Root groups by domain (descending count); recursively group common prefixes of at least two IDs. Mixed levels provide Individual entities; skip redundant single-group levels. Wildcard Scope labels; groups are menu entries, not checkboxes.
- Select All (n) opens a flat checked list for the current scope; Back returns to the originating menu. New leaf lists start checked; stale or newly added IDs cannot inherit a prior selection. Labels show cached field-record counts (unknown if absent); navigation does not query DB.
- Leaf Actions: Clear selected until next scan (default), Add to Ignore List, Delete history of selected entities from DB, Back. Back accepts an empty selection. Submit applies clear/ignore directly; terminal notices use native Close.
- Delete shows a destructive warning (conditional ConstantSelector when supported, otherwise warning in dropdown) but Submit only reports unavailability. No deletion.
- Configure → Orphanic — Manage Ignore List uses the same `EntitySelectionFlow` navigation and direct Submit for removing selected ignored IDs.
- Shared TraceLog uses [Orphanic]. Unique IDs and registry IDs are retained; Recreate entity IDs is optional after checking device assignments.

### Database backend

`backends/` defines database-neutral read, count, copy, delete and Ledger operations. `influxdb_flux.py` implements Flux and the InfluxDB v2 delete API. The linked HA config entry supplies connection settings; the storage identity is a hash of URL, organization and bucket. Setup checks bucket availability, not every write permission. Other backends require implementations and testing.

#### Backend interface and selection

`backends/base.py` defines `HistoryBackend`, `BackendCapabilities`, `LedgerEntry` and `PhysicalHistory`. `backends/__init__.py` resolves the linked connection, creates the backend and exposes connection details.

#### InfluxDB Flux implementation

`backends/influxdb_flux.py` implements inventory, bounds, counts, COPY, DELETE and Ledger access. See [Automatic migration](#automatic-migration) for write verification and tag-preservation limitations; see [Scanner and orphan definition](#scanner-and-orphan-definition) for the read-only inventory contract.

### Diagnostics

Diagnostic output describes execution and test evidence; it does not establish ownership.

#### Diagnostic export

`diagnostics.py` returns the version, backend type/target, write-enabled flag, token-redacted config entry data, options, Timeline/Journal counts and current summary. Treat exports as private diagnostic evidence; follow [CONTRIBUTING](../CONTRIBUTING.md#6-data-safety-and-privacy).

#### TraceLog

`trace.py` emits HA debug messages and, when enabled, UTC-stamped file output to `/config/entity_history_migrator.log`. Prefixes: [EHM], [Migrator], [Orphanic]. File output and HA debug logging are independent; writes and rotation share a thread lock across reloads. Rotation threshold: 2 MiB, one previous file; trace I/O failures are logged.

SETUP/UNLOAD START/DONE report monotonic callback duration; UNLOAD FAILED indicates false platform unload. A separator marks setup start. WORKER START/STOP are separate. Callback times exclude Core restart and background shutdown outside the callback.

LOCK WAIT/CANCELLED and abnormal releases remain visible; routine successful production acquisition/release is suppressed. The live contention diagnostic enables detailed lock traces; CI-only stress testing is quiet. LEDGER APPEND/SKIP/ERROR carry operation context. Trace is diagnostic evidence, not ownership authority.

#### Diagnostic tests

Since 0.9.4.2, installed diagnostic Actions are reserved for checks meaningful on a running HA installation. Algorithmic and synthetic regression tests run in CI, outside the custom component ZIP. See [CONTRIBUTING](../CONTRIBUTING.md) for the policy.

`diagnostics_tests.py`, `services.yaml`: administrator-only Action `entity_history_migrator.run_test`, registered while Trace logging is enabled. Run `test: lock_contention` or `test: all` in Developer Tools → Actions. Both exercise the actual shared history lock with bounded synthetic contenders; all returns a one-test summary. Parameters: `hold_seconds` 1–10, `concurrent_tasks` 2–5 (including holder). No history or persistent metadata writes. Run while Migrator is idle: the probe deliberately holds the shared lock. Concurrent runs and busy admission are rejected; a lock busy at the runner check returns SKIP. Unload cancels and drains the run; disabling Trace logging removes the Action.

CI-only `scripts/diagnostic_routines.py` retains all 22 relocated routines: five synchronization (waiter/holder cancellation, exception, 200-operation stress and executor cancellation), five Timeline, four Monitoring and eight Orphanic. Native CI runs them with the actual production functions, isolated JSON stores and synthetic HA interfaces; static CI also executes the Timeline/Monitoring routines. Orphanic tests preserve the real manager, optional Store injection, event-controlled response delivery and fixture-local registries. No live HA or database access. A simulated query failure intentionally emits an expected error log in CI. All former routine names are rejected by the installed Action. The live contention probe is also exercised in CI; the test implementation is shared, not copied.

These tests do not prove physical disk durability, actual database availability, native Repair UI behavior or physical database-write safety. Use native Reload config entry for callback timing. See [TESTS](../TESTS.md) for exact evidence and remaining gaps.

#### Live end-to-end diagnostics

`diagnostics_e2e.py`: administrator-only `entity_history_migrator.run_e2e` is available with Trace logging. Set `confirm_test_writes: true` explicitly. Run after an independent database backup, with EHM idle, Counter already loaded and the linked InfluxDB recording Counters. Choose one of seven groups or All (fourteen existing scenarios; see TESTS). Start with `migrator.rename`. Real registry events and normal Counter state changes drive actual Worker and Orphanic behavior; no artificial Timeline or Ledger mutations.

| Action selector | Independent scenarios |
|---|---|
| `migrator.rename` | migration_rename, migration_repeated_rename, migration_rename_back, migration_rapid_rename |
| `migrator.delete` | migration_delete, migration_keep |
| `migrator.restore` | migration_restore, migration_restore_rename |
| `orphanic.scan` | orphanic_scan, orphanic_invalidation |
| `orphanic.ignore` | orphanic_ignore |
| `orphanic.clear` | orphanic_clear, orphanic_clear_selected |
| `orphanic.restore` | orphanic_restore |
| `all` | All fourteen scenarios in group order |

The Action returns the existing summary (selected group in `test`, individual scenario names in `tests`); totals count scenarios, not groups. A first non-PASS stops further execution and remaining scenarios report SKIP. Former single-scenario selector values are replaced. Fixtures remain independent, including within a group; grouping is a selector/runner change, not a change to scenario algorithms.

Each scenario allocates random unique IDs and verifies the absence of existing Registry, State Machine, Timeline, Ledger and physical history before using them. Temporary native Counter instances are added to the existing entity component without creating entries in the persistent Helper collection. Restoration uses the same deleted Registry identity. Database verification compares exact field records (measurement, nanosecond time, non-alias tags, field, type, value and multiplicity); target may additionally receive legitimate new live records. Cleanup uses the ordinary durable deletion approval API and Worker with a reviewed plan covering only allocated aliases, exact half-open record coverage and the existing protection guard. No raw deletion fallback. Keep decisions and subsequent restore/delete retain audit evidence. The test drives the normal approval API, not the native Repair UI. Failed/cancelled scenarios retain fixtures for diagnosis; no cleanup on ambiguous ownership. Global Orphanic Scan/Clear cache and normal Repair projections may change; only fixture IDs are used for Ignore/Unignore and selected Clear. The single E2E suite temporarily uses 100 ms idle polling and 100 ms inter-job delays for its allocated identities; fixture rename settling is 1 s (2 s for Rapid Rename). Registry Entry IDs are registered only after verified native fixture creation. The in-memory timing scope is cleared on success, failure or cancellation, and never persisted. Ordinary jobs retain normal settling, retry and inter-job delay; their idle admission may be polled sooner during a test. Diagnostic state/data predicates poll at 100 ms; actual state changes and all full Orphanic scans remain. Before accepting a new fixture history baseline, the diagnostic observes allocated Counter state-change events and uses the linked HA InfluxDB runtime's event converter to establish all expected field records (measurement, timestamp, field, type, value and multiplicity). It waits for their actual database visibility, not merely the numeric counter values, and retains exact full-snapshot comparisons including tags. The converter is an HA implementation interface, not a second recording path; missing converter skips the test and incompatible timestamp precision or incomplete recording fails closed. Rapid Rename holds only the allocated identity's settling override while issuing consecutive Registry events and waiting for complete intermediate recording, then restores its normal test delay. The scoped listener is removed on success, error or cancellation. Scan wait timing is traced. Ingestion, storage and inventory-query latency may dominate the remaining duration. A long Action may fail to return a frontend response even though server-side execution continues; use TraceLog START/PASS/FAIL/CANCELLED/DONE to establish the actual result before rerunning. The owner deferred asynchronous result retrieval in 0.9.5.10; grouped calls shorten selection scope; the same optimized timing applies to every group. Long groups as well as All may still time out; see ST-035 and ST-039 in TESTS. No automatic startup test.

## Architectural Rules

### 0.9.4 — Ledger ownership transfer

Normative whole-segment model agreed on 2026-12-08. Identity and snapshot rules are implemented; ownership transfer, revised ownership decisions and Unknown adoption remain deferred. Current storage/encoding is described in [Ledger](#ledger).

#### Segment identity and snapshots

A segment is an indivisible block of history bounded by one half-open time interval under an original Entity ID. It may contain gaps between samples and multiple measurements. Its UUID and time bounds do not change throughout its lifetime. Operations may act on multiple complete segments, but must not split, join, resize or partially modify an existing segment. Do not offer or execute operations that require such changes. Splitting and joining are deferred indefinitely. Merge means ownership adoption, not joining segments.

The Ledger is append-only. Every new segment row contains a complete snapshot, not a delta. Select the highest valid integer segment revision for a segment UUID to determine its current state, independently of wall-clock ordering. Earlier rows remain audit evidence. Resolve latest state across all owners and locations before filtering by current owner or physical alias; filtering historical rows first can revive obsolete claims.

Segment snapshot attributes (the pure `SegmentSnapshot` model; persisted InfluxDB encoding is documented in Ledger):

| Attribute | Meaning |
|---|---|
| `record_id` | Unique row identifier |
| `segment_id` | Immutable segment UUID |
| `segment_revision` | Integer revision starting at 1; increment for each changed snapshot |
| `operation_id` | Operation UUID shared with Journal |
| `timeline_event_id` | Related Timeline event |
| `registry_entry_id` | Current owner, where proven |
| `logical_entity_id` | Original Entity ID; immutable provenance |
| `physical_entity_id` | Current physical location |
| `segment_start` | Immutable inclusive lower time bound |
| `segment_stop` | Immutable exclusive upper time bound |
| `segment_state` | normal, archived or deleted |
| `record_count` | Control count of physical field records, verified for the relevant operation |
| `created_at` | Snapshot creation timestamp |

The pair (`segment_id`, `segment_revision`) must be unique; a retry uses the same planned revision and row identity. Reject conflicting snapshots for the same revision and inconsistent revision sequences rather than selecting arbitrarily. Timestamps remain for audit, not revision ordering. Persist assigned IDs and intended revisions in Journal before writes. Keep initialization/schema and operation intent/completion evidence separate from segment snapshots within the same Ledger measurement; keep their encoding separate from the model. Preserve recovery protections. No superseded state is needed because segment splitting/joining is out of scope.

#### Segment operations

This table defines the segment-operation semantics. The future Merge and provenance-preserving Archive of tracked foreign segments are not enabled in the current baseline; see the planned ownership policy.

| Operation | Effect on the segment snapshot |
|---|---|
| Migration | Change physical location, preserve owner and origin |
| Merge | Change owner, preserving origin and segment UUID; change location only as needed |
| Archive | Change location and state to archived; preserve known provenance |
| Delete | Record verified physical removal with state deleted |
| Keep | No change to owner or location |

Every changed state is appended under the same segment UUID; a transfer of an entire existing segment requires one new owner snapshot rather than separately terminating and recreating that segment. Archived segments are excluded from automatic migration. Deleted segments retain removal evidence; stale Timeline observations must not revive moved, transferred, archived or deleted history. Verify actual database records; record_count alone does not establish content identity.

#### Initial installation and segment creation

On a clean installation, create Timeline baseline, begin monitoring, initialize the empty Journal and initialize the Ledger with its schema/initialization marker only. Do not enumerate historical records or prepopulate segments. Materialize proven history only when relevant work requires it. For the future read-only ownership evidence rules, see [Terminology and authority](#terminology-and-authority).

Pre-baseline and monitoring-gap history follow the same Unknown rules. Unknown history left untouched is not registered in the Ledger. In the deferred ownership workflow, explicitly approved adoption of Unknown history creates a segment with a UUID and assigns the owner. Never fabricate prior ownership. An unknown-source decline leaves the data untouched and does not create an ownership segment. The precise recording of Archive/Delete outcomes for previously untracked Unknown target history is to be finalized with operation recovery design.

#### Journal and Worker responsibilities

Journal primarily controls Worker admission, scheduling, persisted approvals, precise write plans, progress and recovery; it is not primarily an operation archive or a second ownership authority. Use a distinct operation UUID, shared across Journal and associated Ledger snapshots. Timeline event ID identifies the lifecycle event, not the operation: one event may require several independent operations. A single operation may affect many segments; a segment may be affected by many operations.

Journal persists the claimed approved plan and IDs before writes; the independent Worker claims and executes the admitted job. Worker obtains current segment states, verifies the physical scope, performs and verifies the operation, appends the resulting snapshots, then marks completion in Journal. Retry must reuse the persisted identifiers and plan. Do not assume database writes and local storage saves are atomic together. Retain sufficient operation/segment provenance for eventual Operation History and safe Undo eligibility; those UIs and reverse operations remain deferred.

#### Whole-segment operation safety

- Before any physical write, persist the exact approved plan, operation UUID, affected segment UUIDs, expected previous revisions and planned new revisions. Resume after interruption using the same identifiers and verified physical and Ledger evidence; continue only verifiably safe unfinished steps. Stop on ambiguous or inconsistent evidence. Handle interruptions before, during and after physical writes, Ledger append and Journal completion.
- Before creating a segment, check existing effective and historical evidence, including previous owners and physical aliases. Do not recreate moved or removed claims from stale Timeline observations. Block all operations requiring partial segment changes.

Verify these rules with regression tests, including reload/crash recovery and disposable-bucket data verification. Follow CONTRIBUTING for approval and storage compatibility, and TESTS for evidence. Issue #4 terminology changes remain deferred.

### 0.9.x — Serialization and write safety

Retain shared history_lock, existing Worker and per-entity lifecycle jobs; no new parallel engine or dependency graph. Process approved conflict resolutions before automatic Ready migrations; the future ownership workflow must reanalyze after resolution. Preserve Orphanic's independent scanning and existing gate. Unresolved/failed jobs block affected entities, not unrelated Ready jobs.

Before activating write paths, review storage identity and Ledger marker mismatches, approved scope/revision, current Registry, real counts and content, point collision safety, recovery after interrupted writes, and idempotent metadata updates. Verify COPY in an isolated bucket before deletion: all original measurements, fields, values/types, timestamps and tags (except intended alias change), unrelated data unchanged, and no loss from collisions. Counts alone are insufficient (Issue #5). Do not assume database atomicity against external writers. No automatic migration may destroy the live entity's own history. Exact recovery stages and storage identity mismatch handling still require implementation review.

TraceLog initialization and verification messages include the actual Ledger measurement name:
```text
LEDGER '_ehm_ledger_<ha_instance_id>' INITIALIZED
LEDGER '_ehm_ledger_<ha_instance_id>' VERIFIED
```
Never publish actual instance IDs in repository evidence.

## Planned architecture changes

**Planned Architecture — not implemented.** The current baseline does not include the discontinued monolithic OA. The following agreed future workflow and open design questions require separate implementation approval. Milestone sequencing is in [ROADMAP](../ROADMAP.md).

### 0.9.5 — Ownership analysis and decision rules

Agreed with the owner on 2026-12-08; planned, not implemented. These rules supersede the earlier 2026-12-06 conflict and Merge eligibility design. The restored baseline retains the existing legacy workflow and disabled Merge. The exploratory 0.9.5–0.9.5.5 standalone OA is discontinued. Its historical API and full-history response are not the approved architecture for the next implementation. Preserve the ownership and decision rules below.

#### Terminology and authority

- **Live Entity:** an entity currently registered and functioning in HA. Registry membership alone does not establish availability; check both the active Entity Registry and State Machine when testing whether an Entity ID is free.
- **Orphaned History:** physical history under an Entity ID with no corresponding current entity. Immediately before a successful HA Rename, the previous target history is orphaned in the normal single-HA-writer model, because HA does not allow simultaneous live entities with the same Entity ID. It may belong to the same identity, another identity, multiple identities, or an unknown owner. This is not a guarantee against external writers.
- **Known:** proven own history relative to the live entity's Registry Entry ID. **Foreign:** proven history of another identity. **Unknown:** ownership cannot be proven. Unknown by itself is not a conflict. The HA Rename has already happened; EHM repairs history, not the Registry rename.
- Timeline remains append-only lifecycle evidence; Ledger is append-only evidence of processed history and its current ownership/location. Backend establishes which physical records actually exist. Read-only Ownership Analysis consults effective Ledger states first for covered scopes, then Timeline with observed monitoring coverage for otherwise unprocessed history. Missing or contradictory ownership evidence is Unknown; a terminated or moved Ledger scope cannot be revived by Timeline fallback. Metadata without physical records does not create a history conflict.
- Ownership evidence must use unambiguous half-open scopes with proven ownership where available. Do not define ownership per measurement or create overlapping effective ownership claims. No writes or ownership changes in analysis. Ordinary monitored live history need not be continuously written to Ledger. The representation, function return contracts and when physical counts or units are fetched are intentionally open.

#### Ownership analysis design — open

**Agreed component responsibilities (2026-12-15).** The Migrator owns all coordination of ownership queries and interpretation of their combined results. Extend the existing `migrator/ownership.py` as the home of read-only Ownership Analysis (OA), rather than introducing a second analysis module. Keep component-specific evidence readers and operations in their respective modules. OA requests the necessary facts through their interfaces; each provider remains independent of the overall analysis purpose.

Paths below are relative to `custom_components/entity_history_migrator/`.

| Module | Responsibility |
|---|---|
| `migrator/ownership.py` | Coordinate evidence queries, combine their results and determine ownership; no writes, approvals or migration decisions. |
| `migrator/timeline.py`, `migrator/monitoring.py` | Provide lifecycle facts and monitoring coverage through Eventor. |
| `migrator/ledger.py` | Provide effective segment ownership, bounds, location and state through Ledger readers. |
| `backends/base.py` and backend implementations | Provide physical history observations, including counts, time ranges and units; encapsulate database access. |
| `migrator/manager.py` | Request the analysis required by the lifecycle workflow, evaluate its findings against policy and decide the next action. |
| `migrator/journal.py` | Persist workflow state, reviewed scopes, decisions and approved instructions. |
| `worker.py` | Validate and execute approved instructions; never choose an alternative operation. |

Reuse existing functions and extend the component that owns the relevant responsibility when necessary. Do not copy Timeline, Ledger or backend logic into OA. This is the agreed target architecture, not a claim that the new OA is already implemented. Exact interfaces, placement of individual helper functions and implementation scope remain subject to review.

The next design starts from actual consumers and required answers, using the existing Ledger, Timeline, Monitoring and backend evidence readers. The owner favors a coherent collection of read-only functions with a single shared interpretation of ownership rather than a universal full-history computation. Separate ownership evidence from physical observation where useful. Exact function contracts, common result shape, range semantics, physical aggregation and caller integration require review and approval. Do not introduce another parallel algorithm; follow [CONTRIBUTING](../CONTRIBUTING.md#before-adding-a-new-function). Retain independent aggregate verification as a regression requirement if a complete physical-history diagnostic is introduced, not as a substitute for ownership/content/recovery checks. See the [architecture checkpoint](../docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) for observations and rationale. No replacement OA is included in the current baseline.

#### Lifecycle admission and issue priority

Analyze relevant existing history on Create, Rename and Restore, including zero-source and non-overlapping target history. On Rename, protect all new live data after the rename boundary and all proven own history, including rename-back. A target containing only proven own history is not a conflict; a mixed target is a conflict only for its Unknown/Foreign scopes. Do not equate every record under the target alias with conflicting history.

For each Registry Entry ID, at most one active migration Repair at a time. Journal may retain both findings; present them in this order:

1. **Target history exists:** unresolved earlier target history not proven to belong to the live entity. It blocks that entity's migration regardless of temporal overlap with source.
2. **Unknown source history exists:** an ownership decision, not a blocking target conflict. Present only after target resolution and reanalysis if actual Unknown source records remain.
3. **Ready:** migrate proven own history plus any explicitly adopted source history. Skip unnecessary steps; no data and no unresolved issue is a no-source outcome. Do not move Known history prematurely while a decision for that entity remains pending.

Resolve each entity independently. For example, ten simultaneous renames with three conflicts allow the other seven Ready jobs to proceed. No global migration block due merely to another entity's unresolved Repair. Preserve the existing Orphanic scan gate separately. Reanalyze after every resolution and revalidate the current Registry identity, revision and exact approved history scope before execution. New or changed data must not inherit stale approval. No Migrator Ignore action.

#### Target history exists — allowed outcomes

Treat all conflicting target scopes together, even if they have multiple known, partly known or unknown former owners. Never include the live entity's proven own history or new post-event samples in Archive/Delete.

| Target units compatible with the live entity and history | Temporal overlap with any source history (Known or Unknown) | Offered actions |
|---|---|---|
| Proven compatible | None | Merge, Archive, Delete |
| Proven compatible | Any | Archive, Delete |
| Incompatible or unverified | Either | Archive, Delete |

Merge also requires the same domain and safe separation from other protected live/own history. Use conservative non-overlap of reviewed history time ranges, not merely absence of identical InfluxDB point keys. This intentionally supersedes the earlier allowance for overlapping Merge and aims to preserve interval-based reversibility. Exact range/overlap calculation and approval revalidation remain implementation decisions; do not infer safety from counts. Compatible units such as V/mV or °C/°F and identical custom units belong to one scope; preserve original measurements, values, fields, types and tags without numerical conversion or unit normalization. Do not offer partial measurement/unit-selective Merge. Review unitless/unknown unit handling conservatively.

- **Merge:** explicitly adopt all reviewed conflicting target history into the live entity's ownership; terminate former owners' effective claims. A target-only adoption may require no physical COPY.
- **Archive:** move the reviewed conflicting scopes to one unique unused archive alias in the original domain. Preserve known provenance, exclude archived data from automatic migration and add the archive alias to the existing storage-scoped Orphanic Ignore List after successful archival. If Ignore List persistence fails, archival remains valid and Orphanic can report it later. No separate Archive List.
- **Delete:** delete only the explicitly approved conflicting scopes after revalidation and verify removal.
- Do not offer arbitrary custom Rename or Ignore for this conflict. The agreed outcomes are Merge, Archive and Delete, with Merge conditional as above.

Archive naming (for example a dated suffix) and exact uniqueness checks against Registry, State Machine and physical backend data must be finalized before implementation. Keep/Delete for a deleted live entity remains a separate workflow.

#### Unknown source history exists

Apply one rule regardless of pre-baseline history or monitoring gaps. Once target conflicts are resolved, present exactly two choices if actual Unknown source history remains:

- **Migrate all history:** explicitly adopt the reviewed Unknown source scopes and migrate together with Known own history, subject to safe/compatible operation planning.
- **Migrate known history only:** migrate proven own scopes and leave Unknown source history unchanged under its existing alias for Orphanic when eligible.

No per-interval selector, Delete or Archive in this dialog. No automatic adoption. Reanalysis must retain the user's approved decision for the reviewed scope without repeatedly asking or extending it to new scopes. Exact persisted decision and eligibility handling remain to be designed.

Use the existing Journal gap/scope IDs. Evaluate relevant monitoring gaps on lifecycle analysis/startup reconciliation; no blanket scan of all aliases on restart or pre-baseline scan on installation. No actual records means no gap Repair. Persist successful evaluated results before marking a scope checked; DB failure leaves it unchecked. Checked is not proof of ownership and does not suppress unevaluated scopes. Missed intermediate aliases and exact downtime transitions may remain unknowable; Orphanic independently detects absent physical aliases.

### Future — Operation History

Common user-facing EHM configuration menu view for Migrator and Orphanic actions, derived from Journal and Ledger as applicable. No new persistent store or duplicate operation log. Show operation time, module, action, original/target aliases, affected intervals/counts, ownership and result. Future Undo actions (especially non-overlapping Merge) may be offered only when current physical data and durable operation evidence permit safe reversal. Orphanic Deletion will need durable shared Journal operation evidence; exact presentation and reverse operations are deferred. Not part of the current UI.

### 0.9.x — Aggregated Migrator Repairs

[Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Repairs by problem type; support individual and bulk decisions.

Proposed UI: separate Entity Deletion and History Conflicts issues with pending counts. Reuse native group navigation, Select All and explicit subsets; consider device grouping only with reliable evidence. Offer Keep/Delete for selected deletion entries; bulk conflict actions only for independently eligible entries. Use the agreed conflict actions above; detailed grouping, action eligibility and archive mapping still require UI design review.

Aggregate presentation only. Preserve per-identity/event/revision decisions, storage identity, approved scope, durable processing and individual outcomes. Revalidate each entry before approval and execution; new or changed entries cannot inherit approval. Preserve restoration, global scan gate, unresolved and failed items. Close only when none remain. Upgrade from the 0.9.3 format to aggregated Repairs must reconcile existing per-entity decisions without losing work or duplicating approvals; the explicit pre-0.9.2 clean start is a separate maintenance operation. Detailed UI and job admission require approval.

### 0.10.x — Orphanic deletion

Provisional 0.10.x, after ownership revision. Execute explicitly selected IDs through shared Worker, with Migrator priority/global gate. Preserve warning and reviewed scope; revalidate storage identity, Registry, State Machine and eligibility immediately before deletion. Verify outcome and rescan.

Earlier proposals (per-entity continuation, stop on systemic failure, no automatic retry) require review against the new ownership model. Durability, recovery, queue persistence, pause/abort and approval semantics remain open. See [ROADMAP](../ROADMAP.md) for the applicable checkpoints.

### Remaining implementation checks

The [dev.3 source review](REVIEW_0.9.4-dev.3_2026-12-09.md) and subsequent [CHANGELOG](../CHANGELOG.md) and [TESTS](../TESTS.md) describe the dev.4 cleanup and evidence. The following remain open: failed or obsolete partial-write recovery UI, full exact-content verification, full-history versus reviewed-range display, automatic archive Ignore registration, revised ownership decisions, and verification of other Store writers where HA Store may suppress a save failure. The safe tracked-foreign rejection remains intentional. Monitoring-stop on clean HA shutdown and event-driven diagnostic publication are deferred in ROADMAP; preserve idempotent serialized teardown, verified persistence, the heartbeat, Worker idle poll and settling delay in any future implementation.

The restored baseline retains the original timestamp behavior: `SegmentSnapshot` validates timezone-aware datetime boundaries with Python datetime precision; existing Ledger overlap and lifecycle comparisons use timestamp strings. Backend COPY/DELETE and raw diagnostic record handling retain their own nanosecond logic. Do not assume arbitrary equivalent timestamp spellings or sub-microsecond interval comparisons are normalized by all layers. Review the later exploratory timestamp changes separately before adopting them; no change is made by this documentation update.

## Related documentation

- [Current handover — ownership architecture review](../docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) — historical 0.9.5.5 evidence and reasons for restarting OA design; see ROADMAP for the restored baseline.
- [Historical 0.8.23 handover checkpoint](checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — prior development baseline, results and open tests.
- [Historical ownership checkpoint](checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — acceptance matrix and earlier design; its sole-Worker-writer proposal is superseded by [Serialization and write safety](#09x--serialization-and-write-safety).
- [Historical 0.8.18 checkpoint](checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — superseded roadmap and earlier baseline.
- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) — ownership conflicts on Entity ID reuse.

**Document maintenance:** Follow [CONTRIBUTING](../CONTRIBUTING.md); milestone scope is maintained in [ROADMAP](../ROADMAP.md).

### Historical transition references

The 0.9.2 clean start, temporary Archive Ledger Action, 0.9.3 instance Ledger cutover, clean-start source review and 0.9.4-dev.1 transition instructions are historical, not routine installation procedures. Their complete original text remains available in the [previous Developer Guide at c7d7045](https://github.com/Combinatix/entity-history-migrator/blob/c7d7045578b255ab22d09e9d189fdd38bb3941da/docs/DEVELOPER_GUIDE.md#09x--development-clean-start), alongside CHANGELOG, TESTS and historical checkpoints. Current metadata admission and reset behavior is documented above.
