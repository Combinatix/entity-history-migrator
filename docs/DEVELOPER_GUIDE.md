# Entity History Migrator — Developer Guide

**Implemented:** 0.9.3 · **Updated:** 2026-12-06

Technical reference for the current source, component boundaries and history operations. Planned behavior is confined to the final design section and is not implemented. See [ROADMAP](../ROADMAP.md) for milestones, [TESTS](../TESTS.md) for evidence and [CONTRIBUTING](../CONTRIBUTING.md) for development rules.

## Architecture

EHM contains two Home Assistant devices/modules: Migrator and Orphanic, with a shared backend.

```mermaid
flowchart TD
    EHM[Entity History Migrator]
    EHM --> M[Migrator: history ownership management]
    EHM --> O[Orphanic: orphaned history detection]
    M --- T[Timeline]
    M --- J[Journal]
    M --- L[Ledger logic]
    M --- OW[Ownership]
    M --- R[Migrator Repairs]
    O --- S[Scanner]
    O --- C[Scan cache]
    O --- I[Ignore List]
    O --- OR[Orphanic Repairs]
    M --> W[Worker: history operation execution]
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
├── const.py, manifest.json
├── worker.py
├── helpers.py, entity_navigation.py
├── repairs.py
├── sensor.py, button.py, binary_sensor.py
├── migrator/
│   ├── timeline.py
│   ├── journal.py
│   ├── ledger.py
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
├── diagnostics.py, diagnostics_tests.py
├── trace.py, services.yaml
├── strings.json, translations/en.json
└── brand/
```

Package marker files are omitted where they contain no component logic. Worker is at integration root but executes Migrator work only in 0.9.3; Orphanic Scanner is independent.

## Integration and shared infrastructure

Home Assistant entry points and shared execution helpers reside at the integration root.

### Integration lifecycle and Registry Listener

`__init__.py` listens for Entity Registry create, update and remove events. It maintains a RAM cache of Entity ID → stable Registry Entry ID so deletion can be recorded after the entry disappears. Lifecycle notifications are captured with event-time snapshots and processed serially in delivery order.

- Rename: append lifecycle event and register a Journal revision.
- Delete: append event, close active migration work, reconcile Ledger metadata and optionally create a Deletion Repair.
- Ordinary Create: append a Create fact and update cache; no Create history analysis yet. Baseline records the first observation of an existing identity.
- Restore of the same identity: append Restore; reconcile the previous Deletion Repair (see [Entity Restoration](#entity-restoration)).

Startup snapshots current active Registry entries through HA interfaces and batches Baseline events for identities absent from Timeline. A listener captures entry snapshots and buffers notifications during reconciliation. Known identities missing from the snapshot or using a different alias are recorded with explicitly estimated observation boundaries; no dependency on deleted Registry entries or direct reading of HA internal files. Global monitoring coverage delimits the gaps even if the alias appears unchanged. Intermediate aliases cannot be reconstructed. Failed lifecycle processing invalidates coverage and pauses new Worker jobs and scans until reload.

Setup and unload are handled in `__init__.py`; see [TraceLog](#tracelog) for callback timing.

### Configuration and HA platforms

- `config_flow.py`: single-instance setup, linked InfluxDB v2 entry, settings and Orphanic Ignore List navigation.
- `const.py`, `manifest.json`: version, constants, storage identifiers and dependency declaration.
- `sensor.py`, `button.py`, `binary_sensor.py`: diagnostic entities for Migrator and Orphanic, including Scan, Clear Scan and Blocked by Migrator.
- `repairs.py`: HA Repairs entry point dispatches to Migrator conflict/deletion flows or Orphanic.
- `strings.json`, `translations/en.json`: English UI text. See [CONTRIBUTING](../CONTRIBUTING.md#7-repairs-text-and-translations) for translation rules.

### Worker

**Location:** `worker.py`

Worker claims Journal jobs, analyzes history, executes writes and verifies counts. Priority:

1. Approved archival.
2. Approved removal of conflicting history.
3. Approved Merge.
4. Automatic migration in Ready state.
5. Approved resolution of deleted entity history.
6. Analysis of new requests.

Idle poll: 5 s; inter-job delay: 10 s; rename settling delay: 0–3600 s (default 60).

See [Migrator](#migrator) for analysis and write rules. Orphanic deletion is not yet a Worker job.

### Synchronization and shared helpers

Worker, Registry Listener, startup reconciliation and Repairs share a reload-stable `history_lock` for history operations, including verification and Ledger writes. Executor mutations drain before lock release on cancellation. Timeline and Journal have separate locks; lifecycle recording can continue during history work. `worker_lock` protects Worker lifetime. No lock is held merely while waiting for the next job. This does not protect against external writers or replace crash recovery.

`helpers.py` provides `async_history_operation()`, `async_run_write()`, `unit_classes()` and `format_timestamp()`. The history operation and executor helpers enforce the synchronization described above; unit and timestamp helpers centralize HA-specific formatting and compatibility checks.

### Entity selection and navigation

`entity_navigation.py` provides `EntityPrefixNavigator`, `EntitySelectionFlow` and `entity_options()`. Orphanic Repairs and Ignore List configuration share domain/prefix grouping, selection snapshots, Select All, Back and submission validation. Concrete actions remain in their own flows. See [Orphanic Repairs and navigation](#orphanic-repairs-and-navigation).

## Migrator

`migrator/` contains lifecycle storage, ownership evaluation, Ledger logic, Repairs and status projections. Registry Listener and Worker execute the workflows from the integration root.

### Timeline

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

### Monitoring coverage

**Location:** `migrator/monitoring.py`  
**Storage:** `.storage/entity_history_migrator.monitoring` (version 1; current session ID, `running`, `last_seen`)

Global `monitoring_start` and `monitoring_stop` facts reside in the append-only Timeline but are excluded from entity lifecycle grouping and rename revisions. One session starts at the Registry snapshot/listener boundary and ends when the listener is detached and queued lifecycle events have drained. A small independent Store is overwritten every 60 seconds only when the capture queue is empty and monitoring is healthy. Heartbeats never rewrite Timeline and do not write to InfluxDB. Pending processing (including DB metadata work) can conservatively delay checkpoints.

An interrupted session is closed on next startup at its matching durable `last_seen` or later durably recorded session-tagged lifecycle fact, whichever is later. Missing/mismatched watermark cannot extend the session beyond recorded facts. Failed event processing or storage invalidates coverage; no further checkpoint or new Worker job is admitted until reload. In-flight external operations are not cancelled atomically. UTC clock continuity and HA's event delivery remain assumptions; this is not proof of database content.

Coverage is attached only to detached lifecycle analysis snapshots, not duplicated in persisted per-entity facts. Global gaps are available even if Registry alias is unchanged after reload.

### Journal

**Location:** `migrator/journal.py`  
**Storage:** `.storage/entity_history_migrator.journal`

Persistent requests, analysis, decisions, write plans and processing state for rename revisions.

| Status | Meaning |
|---|---|
| `pending` | Awaiting analysis |
| `analyzing` | Analysis in progress |
| `ready` | Ready for automatic migration |
| `conflict` | Awaiting a user decision |
| `approved_merge` | Approved Merge |
| `approved_delete` | Approved Delete |
| `approved_custom_target` | Approved archival |
| `migrating` | Database operation in progress |
| `completed` | Operation completed |
| `no_source` | Nothing to migrate (within the current analysis scope) |
| `ignored` | Conflict ignored |
| `superseded` | Superseded by a newer revision |
| `retry` | Awaiting another analysis attempt |
| `failed` | Processing failed |

Journal supports restart recovery; failed writes are not automatically retried. Separate deletion requests (`queued`, `review`, `failed`) are keyed by storage identity and event ID. Setup verifies the expected instance Ledger before admitting any work; no separate UUID is persisted in Journal. This is not a unique bucket-generation binding: two buckets with the same HA instance Ledger cannot be distinguished by its name. Full mismatch handling and interrupted-write recovery remain open (FUT-003 in TESTS).

Journal reconciliation indexes entries by Registry ID in RAM. Startup deletion checks load completion evidence once per identity; skip reconstruction only with a recorded deleted marker, completed Keep/Delete and no outstanding request. Missing or incomplete evidence retains recovery; read failures do not establish completion. Journal schema is `timeline-processing-v3`; older schemas are rejected. Four write-claim entry points reuse a common implementation. Analysis retains per-window unit information for eligibility and stores Unknown candidates in `unknown_intervals`. Relevant monitoring gaps are recorded in the same Journal as `gap_checks`, keyed by a stable scope ID derived from gap bounds, requesting Registry identity, alias and interval. A gap ID identifies the complete closed monitoring gap, independent of the candidate alias. All checks remain `unchecked` in 0.9.3; evaluation and the durable `checked` transition are deferred. Unknown candidate windows are not approval or write windows. For existing Merge jobs, `merge_adoption_plan` records the reviewed unknown target scopes, operation/revision ID, request time, target Registry ID, aliases, units and counts; the previous owner remains unknown. This is planned operation evidence, not an implemented transfer or a guarantee of reversibility.

### Ledger

**Location:** `migrator/ledger.py`  
**Storage:** InfluxDB, measurement `_ehm_ledger_{ha_instance_id}`

Append-only database metadata for a registry identity's history segments: logical alias, physical alias, time range, record count and operation state. Lookup supports Registry Entry ID and physical Entity ID within this instance's Ledger. `physical_ledger_scopes()` resolves candidate owners' full histories before considering their latest tracked states; moved-away, removed and non-tracked audit segments are not treated as active. Overlapping positive claims from different owners are Unknown. Results are read-only scope candidates with unverified live counts; this lookup is not yet called by active conflict analysis or allowed to authorize writes.

The measurement name uses HA's native instance ID from `homeassistant.helpers.instance_id.async_get(hass)`. Setup initializes an integer `initialized=1` marker (tag `kind=initialized`) before recording Baselines or starting the Worker. It is not a history segment and is excluded from audit queries and entity history scans. Reload verifies the marker without adding another. An empty local Timeline cannot adopt an instance Ledger with audit rows. Missing expected marker with existing local metadata, malformed marker or failed initialization prevents setup; no automatic recovery, deletion or mismatch Repair. Other instance Ledgers and old fixed-name Ledgers are ignored. Namespacing does not isolate actual entity history shared by multiple HA instances.

Example of the current view of segments:

| Registry ID | Logical ID | Physical ID | From | To |
|---|---|---|---|---|
| A | `sensor.aaa` | `sensor.ccc` | 08:00 | 10:00 |
| A | `sensor.bbb` | `sensor.ccc` | 10:00 | 11:00 |
| A | `sensor.bbb` | `sensor.ccc` | 12:00 | 13:00 |

Migrated segments retain their original logical alias; their current physical alias is `sensor.ccc`. The latest tracked state is selected per exact start/stop interval. `deleted_removed` prevents removed history from becoming active again. Archived history and zero-length `deleted-marker:` audit rows are outside tracked segments. Deletion audit markers retain the event ID without authorizing any physical interval; Known segments are prepared separately. Legacy bootstrap/replay is removed. Completed migration plans with missing required operation evidence fail instead of guessing the physical location. Ledger is passive; it has no background task.

### Ownership and entity identity

`migrator/ownership.py` derives alias intervals from lifecycle events and monitoring coverage. It is computational logic, not a store or task. The common `HistoryScope` describes Known, Unknown and Foreign candidates by full Entity ID, half-open time interval, owner where known, count where verified, and units for compatibility. Live cross-identity evaluation is still planned.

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

### Automatic migration

Worker derives Known closed intervals for the current identity and resolves physical locations through Ledger. It skips removed segments and treats segments already stored under the target alias as trusted. Unknown candidates are logged as `UNKNOWN WINDOW action=deferred` and stored in Journal; no Unknown record queries or new Conflict Repair are enabled in 0.9.3. Persisted write windows must match a derived Known interval and may not expand their approved scope. Missing write plans are rejected rather than reconstructed.

| Analysis result | Decision |
|---|---|
| Unknown target records in any checked window | Conflict (even with zero source records in that window) |
| Source records, no detected conflict | Ready |
| No source records or detected conflicts | No source |

Ready copies each planned source interval, checks source/target field-record counts, deletes the source, checks remaining counts and records the new physical location. Recovery may recognize an already completed copy/delete by counts. Counts do not establish value, field or tag equality, absence of point collisions, or protection against external writers.

The Flux COPY changes `domain` and `entity_id` and leaves timestamps and measurements unchanged. Since 0.9.3 it uses [Flux default tag inference](https://docs.influxdata.com/flux/v0/stdlib/influxdata/influxdb/to/) rather than explicitly limiting tags to those two columns. This is a source-level correction, not proof of actual preservation. The separate `scripts/test_influxdb_copy.py` checks full field-record content, nanosecond timestamps, tag sets, multiple measurements, duplicate-series separation, idempotent COPY and bounded DELETE in an explicitly confirmed empty disposable bucket. It is not run by setup or CI. Actual database execution remains pending ([Issue #5](https://github.com/Combinatix/entity-history-migrator/issues/5)); existing Worker verification is still count-based. DELETE selects physical ID and time range.

### Migrator Repairs and conflicts

`migrator/repairs.py` implements native HA conflict and deletion flows. It displays counts, units, ranges and actions, and records approved decisions in Journal. Worker executes history writes; deletion-plan preparation may also write Ledger metadata under the history lock.

Current actions:

| Action | Behavior |
|---|---|
| Merge | Combine source and conflicting history |
| Delete | Remove conflicting target history and migrate source history |
| Rename historical data | Archive conflicting history and migrate source history |
| Ignore | Leave both histories unchanged and close the current conflict |

Merge unit check: a known unitless current entity is exempt; otherwise identical units or units sharing a HA conversion class are accepted. This check does not convert values or establish collision safety. The current Merge write path requires positive aggregate source and conflict counts; a conflict-only window may occur within a plan.

**Limitation ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)):** analysis checks closed windows for the current identity, not all history under the target alias. Foreign or unknown records outside those windows can go undetected. The Ledger does not yet resolve competing identity claims.

Archive rechecks the proposed ID against Registry and State Machine before archive writes and target deletion. External changes during database calls are not atomically blocked.

### Entity Deletion

Deletion closes the current interval and migration revision. The listener records metadata; it does not delete history. If enabled (off by default), a Deletion Repair offers Keep historical data or Delete historical data. Delete targets tracked ownership intervals before the deletion event, not all history under an alias. Unknown and archived history must remain untouched. The ownership model's limitations still apply.

### Entity Restoration

A return of the same Registry Entry ID opens a new interval. The corresponding unapproved Deletion Repair closes automatically only when the exact Delete–Restore pair exists, no admitted Journal request remains and Ledger confirms no pending decision. A completed decision is final; a leftover issue may close. Queued, review, failed or interrupted decisions remain actionable. If Ledger cannot be read, retain the Repair.

Respect already admitted approvals within their pre-deletion scope; restoration must not delete new history. Stale confirmation cannot admit a new decision after restoration.

### Migrator status and scan gate

Diagnostics in `migrator/status.py` count revisions, not windows: Queued and Failed count current revisions; Completed and Skipped count retained terminal entries (Skipped = ignored + no_source). Queued excludes unresolved conflicts.

`blocking_reason()` evaluates current migration states, open Migrator Repairs and storage-scoped deletion requests; the integration also blocks scans during lifecycle processing. See [Manual scan and Recheck again](#manual-scan-and-recheck-again).

## Orphanic

`orphanic/` owns the independent, read-only Scanner, RAM inventory, persistent Ignore List and Repairs. This section supersedes the original per-issue Recheck proposal.

### Scanner and orphan definition

`orphanic/manager.py`

An orphan is a stored physical Entity ID absent from both Entity Registry (including disabled entities) and State Machine. The Ignore List filters active findings; it does not change classification. Absence is a snapshot observation, not proof of deletion or ownership.

The independent Scanner calls `HistoryBackend.list_physical_history()`, not Worker, Timeline, Journal or Ledger. The Flux backend inventories nonempty `domain`/`entity_id` pairs from the Unix epoch, returning field-record counts and first/last sample timestamps. Incomplete results fail the scan. No history or Ledger writes.

### Manual scan and Recheck again

- **Scan** on the Orphanic device or **Recheck again** in Repairs requests a full background inventory. No startup or periodic scan; no overlapping scans.
- Check **Blocked by Migrator** before querying and before publishing: unfinished, conflicting or failed current migrations; open Migrator Repairs; queued/review/failed deletion requests for this storage identity; lifecycle processing in progress.
- Compare inventory against live Registry and State Machine after the query. Publish only results from the current scan generation when the gate permits.
- Failed or blocked scans retain prior confirmed findings unless independently invalidated. No automatic retry.
- Maintain one aggregated Repair while active findings exist. A successful empty scan, Clear Scan, selection clearing or ignoring the last active items removes the issue without deleting data.

### Session-local inventory and Ignore List

- Findings and last successful scan are RAM-only. Reload/restart starts unscanned, with no Orphanic Repair; Orphaned entities and Last scan are unknown.
- HA Store `entity_history_migrator.orphanic` (version 1) persists only Ignore List and backend storage identity. Load only a matching identity (hash of URL, organization and bucket). Ignore legacy cache fields.
- **Clear Scan:** clear inventory, timestamp, transient blocked/error status and issue; retain ignored IDs and history.
- **Clear selected until next scan:** remove selected active cached IDs; retain timestamp, other findings, ignored IDs and history. Reject stale selections or a running scan.
- Registry create/remove/rename invalidates results; ordinary metadata changes do not. Generation token and state lock reject stale in-flight results. Cache clearing does not request another scan.
- **Add to Ignore List:** persist selected active IDs; rollback on save failure. **Remove from Ignore List:** persist removal, update active findings and request a scan subject to gate/availability. Ignore is a detector filter, not an ownership decision.

Scan status reports scanning, blocked, error, complete or not_scanned. Blocked reflects the last refused/discarded request; the separate Blocked by Migrator diagnostic reports the current gate.

### Orphanic Repairs and navigation

`orphanic/repairs.py` and `config_flow.py`

Orphanic diagnostics: Orphaned entities, Ignored entities, Last scan, Scan status, Scan, Clear Scan, Blocked by Migrator (reason).

- One **Orphanic — Resolve orphaned entity history** issue for active nonignored IDs.
- Root groups by domain (descending count); recursively group common prefixes of at least two IDs. Mixed levels provide Individual entities; skip redundant single-group levels. Wildcard Scope labels; groups are menu entries, not checkboxes.
- Select All (n) opens a flat checked list for the current scope; Back returns to the originating menu. New leaf lists start checked; stale or newly added IDs cannot inherit a prior selection. Labels show cached field-record counts (unknown if absent); navigation does not query DB.
- Leaf Actions: Clear selected until next scan (default), Add to Ignore List, Delete history of selected entities from DB, Back. Back accepts an empty selection. Submit applies clear/ignore directly; terminal notices use native Close.
- Delete shows a destructive warning (conditional ConstantSelector when supported, otherwise warning in dropdown) but Submit only reports unavailability. No deletion.
- Configure → Orphanic — Manage Ignore List uses the same `EntitySelectionFlow` navigation and direct Submit for removing selected ignored IDs.
- Shared TraceLog uses [Orphanic]. Unique IDs and registry IDs are retained; Recreate entity IDs is optional after checking device assignments.

## Database backend

`backends/` defines database-neutral read, count, copy, delete and Ledger operations. `influxdb_flux.py` implements Flux and the InfluxDB v2 delete API. The linked HA config entry supplies connection settings; the storage identity is a hash of URL, organization and bucket. Setup checks bucket availability, not every write permission. Other backends require implementations and testing.

### Backend interface and selection

`backends/base.py` defines `HistoryBackend`, `BackendCapabilities`, `LedgerEntry` and `PhysicalHistory`. `backends/__init__.py` resolves the linked connection, creates the backend and exposes connection details.

### InfluxDB Flux implementation

`backends/influxdb_flux.py` implements inventory, bounds, counts, COPY, DELETE and Ledger access. See [Automatic migration](#automatic-migration) for write verification and tag-preservation limitations; see [Scanner and orphan definition](#scanner-and-orphan-definition) for the read-only inventory contract.

## Diagnostics

Diagnostic output describes execution and test evidence; it does not establish ownership.

### Diagnostic export

`diagnostics.py` returns the version, backend type/target, write-enabled flag, token-redacted config entry data, options, Timeline/Journal counts and current summary. Treat exports as private diagnostic evidence; follow [CONTRIBUTING](../CONTRIBUTING.md#6-data-safety-and-privacy).

### TraceLog

`trace.py` emits HA debug messages and, when enabled, UTC-stamped file output to `/config/entity_history_migrator.log`. Prefixes: [EHM], [Migrator], [Orphanic]. File output and HA debug logging are independent; writes and rotation share a thread lock across reloads. Rotation threshold: 2 MiB, one previous file; trace I/O failures are logged.

SETUP/UNLOAD START/DONE report monotonic callback duration; UNLOAD FAILED indicates false platform unload. A separator marks setup start. WORKER START/STOP are separate. Callback times exclude Core restart and background shutdown outside the callback.

LOCK WAIT/CANCELLED and abnormal releases remain visible; routine successful production acquisition/release is suppressed. Diagnostic runs enable detailed lock traces except stress summaries. LEDGER APPEND/SKIP/ERROR carry operation context. Trace is diagnostic evidence, not ownership authority.

### Diagnostic tests

`diagnostics_tests.py`, `services.yaml`: administrator-only Action `entity_history_migrator.run_test`, registered while Trace logging is enabled.

In Developer Tools → Actions, run `test: all` (15 tests) or one of `lock_contention`, `lock_cancellation`, `lock_holder_cancellation`, `lock_exception`, `lock_stress`, `executor_cancellation`, `timeline_lifecycle`, `timeline_identity_reuse`, `timeline_baseline`, `timeline_intervals`, `timeline_persistence`, `monitoring_lifecycle`, `monitoring_recovery`, `monitoring_gaps`, `monitoring_persistence`. The nine Timeline/Monitoring routines use production logic with isolated in-memory JSON stores, including simulated save failure; they do not prove live HA Registry capture or physical disk persistence. Contention parameters: `hold_seconds` 1–10, `concurrent_tasks` 2–5 (including holder); optional example 10 and 2. Stress executes 200 operations.

Uses the actual shared lock and synthetic executor work; no history or persistent metadata writes. Runs sequentially, returns PASS/FAIL/SKIP/ERROR and durations. Reject concurrent runs or a lock busy at admission; skip tests if the lock is busy later, or after FAIL/ERROR. Unload cancels and drains the run; disabling Trace logging removes the Action.

Run while Migrator is idle. Use native Reload config entry to measure callbacks. See [TESTS](../TESTS.md) for results; synthetic synchronization tests do not establish database-write safety.

## Planned architecture changes

**Full ownership revision not yet implemented.** 0.9.0 adds lifecycle tracking; 0.9.1 adds monitoring coverage and Unknown candidate intervals as the foundation. The following sections describe agreed direction and open proposals. Detailed design and implementation require approval. Milestone scope: [ROADMAP](../ROADMAP.md).

### 0.9.x — Development clean start

Agreed for the owner's pre-release test environment (2026-12-06). A deliberate metadata reset replaces the previously considered legacy-format conversion. Preserve all measurement history. The old Ledger is archived, not discarded; keep a matched backup of Timeline, Journal, Monitoring and Ledger for audit/recovery. Retain the existing HA configuration entry, device/unique IDs, linked backend and storage-scoped Orphanic Ignore List. No blanket removal of HA storage, Registry entries, ignored entities or unrelated measurements. No automatic reset on install/upgrade.

#### Archive Ledger — temporary administrator Action

Historical transition Action `entity_history_migrator.archive_ledger` (implemented in 0.9.2-dev.1, removed in 0.9.2), explicitly invoked in Developer Tools → Actions by the owner after a verified backup. No execution as part of normal setup, diagnostics or automatic upgrade. Use the existing linked backend; confirm the target and exact reserved source measurement `_entity_history_migrator_meta`. Generate the archive name using the date `_entity_history_migrator_meta_archived_YYYY_MM_DD`, then `_1`, `_2`, etc. for collisions. Never overwrite or merge into an existing archive. Distinguish this metadata archive from archival of an entity's measurement history.

- Transition build 0.9.2-dev.1: the existing 0.9.1 engine loads normally. Require idle state and no lifecycle changes during the Action, reuse the existing shared history lock and idle gate, and recheck the gate and storage identity before removal. Detach the Registry Listener and close Worker admission immediately before removing the verified source; no separate Maintenance Mode. Disable EHM afterward; do not reload or restart the transition build with the discarded Ledger and old stores. If finalization fails, retain the archive and backup and do not reload until resolved. This is a manual development cutover, not crash-atomic archival.
- Copy only the exact active Ledger measurement to the unused archive measurement, preserving every field, value/type, tag and timestamp; verify full content equivalence apart from the measurement name and verify unchanged source before removing it. Count equality alone is insufficient. Use exact reviewed measurement predicate and bounded coverage of all source points; no bucket-wide delete. Verify the source is empty and archive intact. No other history or archive measurements may be modified. Verify against an isolated bucket first.
- Empty source: no-op with a clear result. If verification or copying fails, do not delete the source. If removal fails after verified copy, preserve the archive, report the failure and block cutover until resolved. Never treat a partial reset as complete. Do not assume database atomicity against external writers. Report archive name and counts without credentials.
- In 0.9.2-dev.1 the owner ran `entity_history_migrator.archive_ledger` in preview and execution mode, and reported success for all 1,045 records (see TESTS). The Action has been removed in 0.9.2. Implementation and execution are distinct: a build never authorizes or triggers archival. No new permanent Archive Ledger list.

#### Cutover

1. Confirm backup and idle state; archive the active Ledger and verify successful completion. Keep old metadata and archived Ledger together for possible manual restoration.
2. With EHM fully stopped, back up/move only the three active stores (`entity_history_migrator.timeline`, `entity_history_migrator.journal`, `entity_history_migrator.monitoring`) out of the active storage location. Keep `entity_history_migrator.orphanic`. Remove only stale EHM migration/deletion Repairs that refer to the discarded metadata, not unrelated HA issues. Do not restart the old engine in between.
3. Start 0.9.2 with empty ownership metadata and the verified empty active Ledger. Record new Baseline observations; all prior history is pre-baseline, not automatically Known. No bulk inventory or migration of old records on setup. Preserve archived Ledger measurement(s) and historical data. Verify Ignore List and fresh baseline/session/Journal state.
4. Unknown old schemas, mixed generations or incomplete reset must fail safely rather than silently rebuild ownership or delete data. Normal restart/crash recovery within the new model remains required. A future full install and public upgrade policy must be tested separately.

#### 0.9.3 — Instance Ledger cutover

The owner approved a further manual pre-release reset on 2026-12-06 to use the HA instance ID as the Ledger measurement suffix. No conversion/import or automatic removal of the fixed-name 0.9.2 Ledger.

1. Disable EHM while idle. Back up the current active Ledger and matching Timeline, Journal and Monitoring stores if retaining the 0.9.2 test evidence.
2. With EHM stopped, move/remove only `entity_history_migrator.timeline`, `entity_history_migrator.journal` and `entity_history_migrator.monitoring` from active HA storage. Keep `entity_history_migrator.orphanic`, the HA config entry and `core.uuid`. Leave all entity history and archived Ledger measurements untouched.
3. The old active measurement `_entity_history_migrator_meta` is ignored by 0.9.3; manual removal by the owner is optional for the new build to operate. Do not remove any other measurements or a Ledger belonging to another HA instance.
4. Replace the integration files, restart HA Core, then enable EHM. Setup creates and verifies the new marker, records new Baselines and opens a monitoring session. Verify `LEDGER INITIALIZED` on first setup and `LEDGER VERIFIED` after reload, without a duplicate marker. Earlier entity history becomes pre-baseline; no automatic claims/import.
5. The missing-marker setup guard is only a fail-closed check, not a complete Identity Mismatch workflow. If another bucket contains a matching marker from this HA instance, or the HA instance ID/database has been cloned, it may not be distinguishable. Use a single logical HA installation per Ledger. The marker is subject to bucket retention; an expired marker must not silently authorize a new Ledger with existing local facts. Detailed mismatch resolution is deferred.

#### Source review — clean-start cleanup

Review of 0.9.1 source at [1e7e304](https://github.com/Combinatix/entity-history-migrator/commit/1e7e304410a98fd765a54b334ea35eaea0a2d016). 0.9.2 implements the Timeline, Ownership, Journal, legacy Ledger, missing-plan Worker and obsolete per-event Repair cleanup below. Current-format pending-decision support, existing retained backend/Orphanic configuration compatibility and `current_alias_start()` remain. Broader backend scoping, Worker COPY/DELETE refactoring and Ledger query reduction remain pending.

| Component | Remove/simplify after clean start | Preserve |
|---|---|---|
| Timeline / lifecycle listener | `ownership_start`, duplicate legacy Rename keys, `_normalize_event()` conversion, legacy `RenameTimeline` / `RenameEvent` aliases and unused `rename_events_through()`; remove `monitoring_aware` if every deletion is a current-format audit marker | Baseline/Create/Rename/Delete/Restore, stable event IDs, capture ordering, estimated boundaries, monitoring sessions, persistent save semantics |
| Ownership | First-event Rename/Delete epoch fallback, pre-monitoring legacy Known interval exception, old key fallbacks; derive intervals once and pass derived coverage explicitly | Unknown gaps, half-open intervals, current monitoring boundary and valid open/closed interval derivation |
| Journal | `_ledger_model_version`, `_measurement_count_model_version`, old `approved_replace` and missing-old-analysis-field conversions; common claim implementation | Durable approved scope, storage binding, current revision checks, failed/superseded states and recovery of current-format interrupted jobs |
| Ledger | Legacy baseline bootstrap and replay of pre-Ledger completed writes in `ensure_ledger()`, `_journal_plan()` / `_events_through_id()` where only used by replay, legacy non-marker deletion branch and epoch fallbacks in decision markers | Recording new Known segments, physical location, idempotent metadata, verified deletion and ownership termination; existing startup completion optimization and live recovery |
| Worker | Legacy reconstruction of missing approved write plans in `_async_build_write_plan()`; reuse common validation/COPY/DELETE verification and claim mechanics where genuinely shared | Mandatory persisted exact scope, verification, stale checks, failure handling and normal retry/recovery, Worker priority and shared lock |
| Repairs | Old informational deletion issue compatibility after explicit stale-issue cleanup; review legacy Ledger-only interrupted-decision exception | Current deletion/restoration workflow, queued approvals, stale-dialog safety; do not remove active pending-decision support merely because its comments say legacy |
| Orphanic / backend configuration | Remove old scan-cache cleanup or legacy backend configuration branches only if actual retained storage/config has been verified compatible | Existing Ignore List, independent scan and gate, existing config entry, backend abstraction |

Do not globally remove epoch constants: full-history inventory and explicit pre-baseline queries still need a history lower bound, but it is never evidence of ownership. `current_alias_start()` has diagnostic coverage; remove it only together with an intentional test revision if genuinely unused. Keep `old_entity_id` where supplied by HA Registry event payloads; do not confuse it with duplicate persisted Timeline keys. Review Journal's self-contained approval snapshots separately from Timeline redundancy. Issue #4 terminology is still deferred unless specifically approved.

Use explicit new-format schema validation, not silent fallback, after the deliberate reset. Source line reduction is a goal, not a quota. Reassess the exact diff, tests and API contracts before the build. Do not activate new conflict rules or remove Migrator Ignore in the infrastructure build; see the revised build sequence.

### 0.9.x — Ownership conflict rule

Agreed design (2026-12-06), not yet implemented. Stable Registry Entry ID identifies the owner; Entity ID is an alias. Ownership and history operation scopes use full Entity ID (including domain), time interval and Registry identity where known, not individual measurements or units.

| Existing history | Decision |
|---|---|
| None | Automatic migration, if needed |
| Known: proven same Registry Entry ID | Automatic migration only when safe |
| Foreign: proven different Registry Entry ID | Conflict Repair |
| Unknown: ownership unproven | Explicit decision via Conflict Repair when relevant |

Check all relevant existing history under the target Entity ID on Create, Rename and Restore, including zero-source and non-overlapping history. Foreign and Unknown target history requires a decision even without temporal overlap. A same-identity Restore or rename-back does not revive terminated ownership. No automatic migration may overwrite or remove unresolved Unknown or Foreign history.

### 0.9.x — Monitoring gaps and pre-baseline history

Use a shared Unknown history analysis mechanism, not independent processing engines.

- Give each monitoring gap a stable ID and durable Journal processing status (initially `unchecked`). On startup, analyze gaps relevant to detected lifecycle changes, including known source and target alias candidates. Do not inventory every registered alias on every restart. An unchanged alias may require ownership assessment when a subsequent lifecycle change makes the gap relevant.
- Query actual records; no records means no gap Repair. Group findings by full Entity ID (including domain) and relevant interval; retain unit/measurement information for compatibility assessment, not separate ownership or write scopes. Mark a gap `checked` only after successful analysis and durable recording of the evaluated results; DB failure leaves it unchecked. Checked status is not proof of ownership and must not suppress a later relevant unevaluated scope. 0.9.3 persists stable per-gap and per-scope IDs with unchecked status. Actual evaluated results and the checked transition remain to be designed and enabled.
- Leave intermediate aliases not known to Migrator to Orphanic when absent from Registry and State Machine. Reuse of an intermediate alias during downtime may be invisible.
- No separate pre-baseline scan on installation. Existing registered entities retain their earlier history untouched; Orphanic discovers unregistered physical aliases subject to its normal definition.
- At Rename, if earlier pre-baseline history under the source exists, offer an explicit choice: Migrate all history (recommended), or Migrate known history only. Recommendation applies only when units/domains are compatible and no other ownership conflict prevents it. Declining the additional migration leaves that history intact for Orphanic when eligible; it does not transfer ownership or ignore a blocking target conflict.
- Known limitations: missed intermediate aliases and exact transition times; indistinguishable histories of different owners under the same Entity ID and unit without reliable ownership evidence. Do not add blanket scans or speculative reconstruction to solve these cases. Record the limitations, preserve data and require decisions for detectable ambiguous scopes.

### 0.9.x — Ledger as the ownership authority

Keep the separate database-only Ledger. No per-sample identity metadata or second persistent copy. Extend lookup by physical Entity ID across registry identities; any RAM cache must be derived, invalidatable and storage-scoped.

- One record cannot have two owners; unproven or ambiguous ownership is Unknown.
- Ledger describes effective ownership and physical location. Merge assigns the selected history to the target Registry identity and ends the previous ownership of that scope. Keep is not consent to transfer; Restore cannot revive ended or transferred ownership.
- Journal records the operation, not a second ownership authority. Prepare Merge metadata: operation ID, timestamp, original and target Registry IDs (unknown where unproven), original and target Entity IDs, precise intervals, units/measurements and record counts. Retain sufficient scope information for potential later separation; do not implement Undo Merge or retain per-record backups now.
- Missing or inconsistent Ledger must not authorize unsafe writes. Preserve historical evidence and deterministic IDs. Review interval splitting, transfer, termination, archive and tombstone semantics before implementation. No legacy epoch fallback in the clean-start model. Preserve measurement history and archived metadata evidence as described in the development clean-start section; no speculative downgrade/conversion machinery.

[Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4): proposed field rename `logical_entity_id` → `original_entity_id` (alias at origin), `physical_entity_id` → `stored_entity_id` (database location). Existing names remain in use. Deferred beyond the next build; version and schema changes require approval.

### 0.9.x — Serialization of database operations

Retain the shared `history_lock` described in [Synchronization and shared helpers](#synchronization-and-shared-helpers); no sole-writer refactor or new metadata queue. Keep Orphanic scans independent. Design durable lifecycle jobs, revision checks, revalidation and recovery for the new model. The agreed instance Ledger name is the initial identity mechanism; detailed mismatch handling remains deferred rather than adding per-operation UUIDs.

Retain Worker priority for approved conflict resolutions before automatic migrations. Remove the blocking history, verify the result, update durable evidence and re-analyze before admitting the dependent migration. A job becomes Ready only when no blocking conflict remains. Reuse existing Worker processing rather than build a general dependency graph. Failed or unresolved conflicts remain visible and block the affected migration. The existing Migrator gate continues to protect Orphanic scans.

### 0.9.x — Conflict resolution

Extend existing Conflict Repairs (see [Aggregated Migrator Repairs](#09x--aggregated-migrator-repairs)), not a parallel mechanism.

| Action | Agreed rule |
|---|---|
| Merge | Explicit adoption/transfer to the target owner; compatible units and same domain required |
| Rename | Move the reviewed conflicting history to another eligible Entity ID |
| Archive | Move reviewed history to a unique unused archive alias in the original domain, record archive in Ledger and operation in Journal |
| Delete | Remove only explicitly approved history scope, with verification |
| Ignore | Remove from Migrator; leave undecided Repair open |

Keep/Delete for deleted entities remains separate; deletion must not remove unapproved Unknown or archived history. Conflict Repairs close only after resolution, not by ignoring an obstacle. Re-analyze after resolutions.

Retain Home Assistant unit-class compatibility (e.g. V/mV, °C/°F) and identical custom units; reject incompatible units and different domains for Merge. Review the existing blanket unitless exemption against the agreed compatibility rule.

**Agreed scope rule (2026-12-06):** Compatible units such as V and mV are one history scope. Do not split ownership, Ledger segments, Rename, COPY, DELETE or Merge operations by measurement or unit. Process all measurements within the reviewed entity/time scope together; measurement and unit information is used for compatibility assessment, not for selecting subsets of a write. If the combined history is incompatible, do not offer a partial unit-selective Merge. Preserve original measurements, values and types without numerical conversion or unit normalization. Selective measurement conversion or consolidation belongs to a separate future Convertor device/module, not Migrator; it is unscheduled. Temporal overlap alone is not a categorical Merge ban; point collisions can make an explicitly approved Merge irreversible (accepted limitation). Do not promise Undo Merge. Exact collision handling, approval wording and verification still require implementation review; automatic migration must not destroy data.

An archive alias may use a suffix such as `counter.foo_bar_archived_2026_12_04`, with uniqueness and live Registry/State Machine/backend checks. Preserve archive scope and known origin; exclude archived history from automatic ownership migration. After successful archival, add the archive alias to the existing storage-scoped Orphanic Ignore List via its public mechanism. Orphanic remains an independent auditor: no reads of Migrator Timeline, Journal or Ledger. User can remove the ignored alias later. If Ignore List persistence fails, archival remains valid and Orphanic can report the archive at its next scan. No separate Archive List.

EHM cannot prevent HA's InfluxDB integration from writing new samples under a reused alias. Verify entity/time-scoped count/copy/delete behavior, preservation of all original measurements, fields, values, types, timestamps and tags (apart from the intended alias change), and preservation of unrelated records before enabling new resolution paths. Measurement-specific history write APIs are not required by the agreed Migrator scope. Counts alone do not prove content equality (Issue #5).

### 0.9.x — Build sequence

0.9.2 passed selected runtime regressions (see [TESTS](../TESTS.md#092--runtime-regression-evidence-2026-12-06)). 0.9.3 implements instance Ledger naming/initialization and the initial shared ownership, gap and operation metadata infrastructure; live database verification is pending. Activation of ownership and conflict policy is planned for 0.9.4; aggregated Repairs are provisionally separated into 0.9.5. See [ROADMAP](../ROADMAP.md).

### 0.9.x — Aggregated Migrator Repairs

[Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Repairs by problem type; support individual and bulk decisions.

Proposed UI: separate Entity Deletion and History Conflicts issues with pending counts. Reuse native group navigation, Select All and explicit subsets; consider device grouping only with reliable evidence. Offer Keep/Delete for selected deletion entries; bulk conflict actions only for independently eligible entries. Use the agreed conflict actions above; detailed grouping, action eligibility and archive mapping still require UI design review.

Aggregate presentation only. Preserve per-identity/event/revision decisions, storage identity, approved scope, durable processing and individual outcomes. Revalidate each entry before approval and execution; new or changed entries cannot inherit approval. Preserve restoration, global scan gate, unresolved and failed items. Close only when none remain. Upgrade from the 0.9.3 format to aggregated Repairs must reconcile existing per-entity decisions without losing work or duplicating approvals; the explicit pre-0.9.2 clean start is a separate maintenance operation. Detailed UI and job admission require approval.

### 0.10.x — Orphanic deletion

Provisional 0.10.x, after ownership revision. Execute explicitly selected IDs through shared Worker, with Migrator priority/global gate. Preserve warning and reviewed scope; revalidate storage identity, Registry, State Machine and eligibility immediately before deletion. Verify outcome and rescan.

Earlier proposals (per-entity continuation, stop on systemic failure, no automatic retry) require review against the new ownership model. Durability, recovery, queue persistence, pause/abort and approval semantics remain open. See [ROADMAP](../ROADMAP.md) for the applicable checkpoints.

## Related documentation

- [Current 0.8.23 handover checkpoint](checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — verified development baseline, results and open tests.
- [Historical ownership checkpoint](checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — acceptance matrix and earlier design; its sole-Worker-writer proposal is superseded by [Serialization of database operations](#09x--serialization-of-database-operations).
- [Historical 0.8.18 checkpoint](checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — superseded roadmap and earlier baseline.
- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) — ownership conflicts on Entity ID reuse.

**Document maintenance:** Follow [CONTRIBUTING](../CONTRIBUTING.md); milestone scope is maintained in [ROADMAP](../ROADMAP.md).
