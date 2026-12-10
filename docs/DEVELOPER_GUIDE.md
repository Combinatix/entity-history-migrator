# Entity History Migrator — Developer Guide

**Source candidate:** 0.9.5.5 · **Updated:** 2026-12-11

Technical reference for the current source, component boundaries and history operations. The final design section preserves both the segment-model specification and the deferred ownership policy. CI and runtime acceptance are recorded separately. See [ROADMAP](../ROADMAP.md) for milestones, [TESTS](../TESTS.md) for evidence and [CONTRIBUTING](../CONTRIBUTING.md) for development rules.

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
├── diagnostics.py, diagnostics_tests.py
├── trace.py, services.yaml
├── strings.json, translations/en.json
└── brand/
```

Package marker files are omitted where they contain no component logic. Worker is at integration root and executes Migrator work only in 0.9.4-dev.1; Orphanic Scanner is independent.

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
3. Automatic migration in Ready state.
4. Approved resolution of deleted entity history.
5. Analysis of new requests.

Merge is disabled in UI, admission and execution for this candidate.

Idle poll: 5 s; inter-job delay: 1 s; rename settling delay: 0–3600 s (default 60).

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

Journal primarily controls Worker processing and restart recovery. Schema `timeline-processing-v4` adds a module and operation UUID to admitted requests, and stores the approved whole-segment IDs and revisions. The same operation UUID is used by database evidence. Failed writes are not automatically retried; interrupted active writes can resume only verified steps. Deletion requests remain keyed by storage identity/event ID; resubmissions preserve admitted approvals. A lost Journal cannot authorize a different operation over an existing pending deletion marker. In dev.4, the Journal stages mutations, uses HA Store atomic replacement with actual on-disk envelope readback, drains save cancellation under its lock, then publishes the new snapshot. A failed or unverified save blocks further changes and Worker/Orphanic admission until reload. This verifies the saved file, not power-loss durability. Stale deletion approval can be discarded for a fresh review only if no operation evidence and no decision marker exist; interrupted approvals remain unchanged. Deterministic Ledger recovery blockers are permanent failures rather than transient retries. Recovery across a changed lifecycle after a partial migration still requires manual intervention.

Monitoring gap candidates remain unchecked, and Unknown adoption is not enabled. Setup verifies the instance Ledger; its name is not a unique bucket-generation binding. Full storage mismatch handling remains open.

### Ledger

**Location:** `migrator/ledger.py`, pure rules in `migrator/segment_model.py`  
**Storage:** InfluxDB, measurement `_ehm_ledger_{ha_instance_id}`

Each segment has an immutable UUID, origin and half-open time bounds. Each append is a complete snapshot of its owner, physical location, count and state (`normal`, `archived`, `deleted`), with integer revision starting at 1. The revision is stored as a decimal-string Influx tag and decoded to an integer. The highest valid contiguous revision wins independently of wall-clock order. A deterministic row ID and payload comparison prevent conflicting retries. Lookups by owner, physical alias, original alias, segment ID and operation ID are supported; resolve complete revision histories before filtering. The model supports owner changes, but no ownership-transfer workflow is enabled yet.

Initialization uses `record_type=initialization`, integer field `initialized=2`. Segment snapshots use `record_type=segment`; operation and deletion markers use `record_type=marker` and a separate marker tag. Old markers are rejected. No automatic reset. Observed segment UUIDs and their system-evidence IDs are deterministic, so repeated materialization cannot allocate a new identity for the same proven interval. Actual queued operations use persisted UUIDs. Unknown history left untouched is not registered. Explicit old-policy Archive/Delete of untracked conflicts records an archived/deleted segment with owner `unknown`, not a fabricated owner. No splitting or joining.

A migration appends a new physical-location revision under the same segment UUID; Keep leaves the snapshot unchanged; verified Delete appends a terminal revision. Resolve current claims and reject protected overlapping segments before physical writes. A previous migrated or removed claim must not be reconstructed from Timeline. Ledger is passive and has no background task. Dev.4 batches full segment-revision lookups in groups of up to 50 exact UUID predicates; effective state is still resolved before filtering. The observed-segment path reloads owner rows once after new observations rather than after each one. Reset evidence checks match current-format owner, event, action and operation identity, reject duplicates, contradictory deletion decisions and orphan step markers. Legacy marker inspection remains restricted to reset admission.

### Ownership and entity identity

`migrator/ownership.py` derives alias intervals from lifecycle events and monitoring coverage. It is computational logic, not a store or task. The shared in-memory `HistorySegment` in `migrator/segment_model.py` describes history for both Ledger resolution and Ownership Analysis. The old `HistoryScope` is retained only for unchanged serialized Journal gap checks. Standalone cross-identity evaluation is implemented; automatic admission and decision integration remain planned.

The current ownership analysis preserves original interval boundaries for compatibility with the legacy interval-based workflow. Timeline and observed Monitoring define complete untracked proven ownership boundaries; Ledger defines its immutable segment bounds and original serialized timestamps. Never trim a proven interval to its first or last sample. Bound open coverage at the observation horizon; data outside that coverage remains Unknown. Use actual physical extrema only as fallback for unbounded Unknown history (pre-baseline starts at the first record; an unbounded tail ends at last + 1 ns). Keep monitoring gaps separate even when empty. Retain effective non-deleted Ledger snapshots and untracked closed Known scopes even at zero count; omit empty untracked open, Foreign and Unknown scopes. Use the existing complete-revision Ledger lookup and lifecycle partitioning, with actual field and measurement counts from the established backend functions. Conflicting claims and historical Ledger exclusions may still partition or invalidate a Timeline interval; never expand an approved write to force compatibility. Returned scopes report actual field and measurement counts and units. Batching remains deferred until measurements justify it.

Exact UTC nanosecond parsing and formatting are shared by analysis and snapshot validation in the segment model; Ledger overlap checks compare numeric instants. Legacy migration windows and their stored string identities are deliberately unchanged. Worker compares Timeline admission keys and window overlaps by nanosecond instant; the persisted Ledger source/target snapshot fields and operation evidence still require exact agreement. `verify_migration_recovery()` separates the old recovery checks from `ensure_ledger()`. `register_observed_segment()` prepares revision 1 from a fresh untracked Known HistorySegment, validates shape/owner, historical overlap, counts and units, and preserves deterministic observation identity on retry. Its caller must hold the shared history lock, verify recovery and revalidate current lifecycle/analysis evidence. It is not yet called by automatic processing. A count/units check cannot prove identical point content. Legacy registration, migration, deletion, Repairs and serialized metadata remain unchanged apart from exact Ledger overlap validation.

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

### Standalone Ownership Analysis (0.9.5)

Owner-approved first 0.9.5 build, 2026-12-10. `migrator/ownership.py::analyze_ownership(entity_id, registry_entry_id, *, backend, lifecycle_groups, monitoring_windows)` examines **all existing physical history under one exact Entity ID**. Backend and detached observed lifecycle/monitoring snapshots are technical dependencies; there are no start/stop, Source/Target or action filters. Decision Logic will choose relevant operations later. No history or metadata writes, segment materialization, decision or Repair changes.

The result is a structured object with `entity_id`, reference `registry_entry_id`, and `segments` (which may contain zero-record Ledger or closed Known scopes even if the alias contains no data), plus UTC `started_at` / `finished_at`, monotonic `duration_seconds` and `database_queries`. The latter counts logical backend read calls (one batched revision lookup may issue multiple physical requests); timing covers OA itself, not the HA history-lock wait or lifecycle snapshot preparation. Each segment is the same `HistorySegment` returned by Ledger resolution. The Action enriches a detached copy, not stored evidence. Exact names and meanings:

| HistorySegment field | Meaning |
| --- | --- |
| physical_entity_id | Physical alias under which data exists |
| logical_entity_id | Original alias from Ledger, or proven Timeline alias; null if unproven |
| registry_entry_id | Current owner, null if unproven |
| start, stop | Half-open interval |
| segment_id, segment_revision, segment_state | Ledger identity, revision and state; null if untracked |
| record_id, operation_id, timeline_event_id, created_at | Provenance of the effective Ledger snapshot; null if untracked |
| ledger_record_count | Count stored in the effective Ledger revision, null if untracked |
| record_count, measurement_count, units | Actual queried field count, distinct primary-field measurement count and units, null before querying |
| interval_closed | True for effective Ledger bounds or proven closed lifecycle intervals, false for monitored portions of the active lifecycle interval, null for unproven scope or unanalyzed snapshot |
| classification | Known/Foreign/Unknown relative to the request identity, null before analysis |

Ledger snapshot validation and effective revision resolution operate on HistorySegment directly. The backend's existing LedgerEntry remains the serialization boundary for segment rows and independent operation markers; no persistent schema change. Stored `unknown` is decoded as null in the domain model. Never persist an enriched observation as a revision or equate stored counts with current data. Journal's existing gap-scope keys and old Worker plan formats remain unchanged. The Action input and existing HistorySegment fields remain unchanged; the in-memory model adds measurement_count and interval_closed. The outer response retains its four performance fields. Full evidence boundaries take precedence over physical extrema. Ledger bounds and timestamp strings remain intact, even when outer samples are absent. Resolve all revisions of matching physical/original aliases before evaluating current claims. Historical moved/deleted claims prevent stale Timeline fallback. Overlapping effective Ledger claims are reported as one ambiguous Unknown block with null segment metadata, not split into actionable partial segments. Uncovered intervals use monitored lifecycle claims across relevant identities, including partitioning the current open interval; competing proven owners are Unknown. Query actual counts/units, including measurement counts, and retain empty effective Ledger and closed Known intervals. An overlapping/partitioned claim is not authorization for a partial legacy write; the caller must still check full interval admission. The registration helper rejects open observations. Incomplete/invalid metadata or backend errors fail analysis instead of returning a misleading result. The response is a read-only observation, not an atomic snapshot against external writers or authorization for a later write.

Administrator-only Action `entity_history_migrator.analyze_ownership` is registered while Trace logging is enabled, with the shared diagnostic admission/unload path. Supply entity_id and optionally registry_entry_id; if omitted, infer the current Registry Entry ID for that alias (an unregistered alias requires the explicit reference). Snapshot lifecycle and monitoring on the HA event loop; bound open coverage at observation, reject unsettled/changed lifecycle evidence, use the existing shared history lock and execute DB reads in the executor. The new backend exact-history-bounds method reads signed nanosecond timestamps, separate from the existing second-resolution Repair display bounds. The diagnostic wrapper independently counts every field record under the requested physical alias over the full backend-supported range, before and after the OA call. Its additional verification object contains database_record_count_before, database_record_count (after), oa_record_count (sum of observed segment counts), difference (OA minus after), status (pass/fail/inconclusive), and passed. Pass requires stable before/after totals and exact equality; changed totals are inconclusive even when the final total matches. Read failures propagate. Both count queries are outside OA and excluded from its duration and logical read count. This aggregate verification does not prove correct ownership, identical content, or an atomic snapshot against external writers. No new persistent stores, schema or automatic migration behavior. Native CI and live acceptance are separate (see TESTS).

### Automatic migration

Worker derives Known closed intervals for the current identity and resolves physical locations through Ledger. It skips removed segments and treats segments already stored under the target alias as trusted. Unknown candidates are logged as `UNKNOWN WINDOW action=deferred` and stored in Journal; no Unknown record queries or new Conflict Repair are enabled in 0.9.4-dev.1. Persisted write windows must match a derived Known interval and may not expand their approved scope. Missing write plans are rejected rather than reconstructed.

| Analysis result | Decision |
|---|---|
| Unknown target records in any checked window | Conflict (even with zero source records in that window) |
| Source records, no detected conflict | Ready |
| No source records or detected conflicts | No source |

Ready, existing conflict Delete and Archive share one whole-segment writer. Persist the plan and operation ID before writes; record the operation start, successful copy-count verification and deletion intent before deleting, verify the remaining counts, then append planned snapshots and completion evidence. On restart reuse the plan and IDs. A copied target without durable verification evidence stops recovery without deleting the source. Counts do not establish value, field or tag equality, absence of point collisions, or protection against external writers.

The Flux COPY changes `domain` and `entity_id` and leaves timestamps and measurements unchanged. Since 0.9.3 it uses [Flux default tag inference](https://docs.influxdata.com/flux/v0/stdlib/influxdata/influxdb/to/) rather than explicitly limiting tags to those two columns. This is a source-level correction, not proof of actual preservation. The separate `scripts/test_influxdb_copy.py` checks full field-record content, nanosecond timestamps, tag sets, multiple measurements, duplicate-series separation, idempotent COPY and bounded DELETE in an explicitly confirmed empty disposable bucket. It is not run by setup; the development CI now runs it against a disposable InfluxDB 2.7 service and checks actual Ledger persistence. See TESTS for results. Existing Worker verification is still count-based; full per-operation content verification remains open ([Issue #5](https://github.com/Combinatix/entity-history-migrator/issues/5)). DELETE selects physical ID and time range.

### Migrator Repairs and conflicts

`migrator/repairs.py` implements native HA conflict and deletion flows. It displays counts, units, ranges and actions, and records approved decisions in Journal. Worker executes history writes; deletion-plan preparation may also write Ledger metadata under the history lock.

Current actions:

| Action | Behavior |
|---|---|
| Merge | Disabled in 0.9.4 development builds |
| Delete | Remove conflicting target history and migrate source history |
| Rename historical data | Archive conflicting history and migrate source history |
| Ignore | Leave both histories unchanged and close the current conflict |

Merge is disabled at UI, Journal and Worker boundaries. Unit-compatibility and the future non-overlap rules remain in the deferred ownership design. The old Delete/Archive policy is limited to untracked conflicting history and refuses intersections with other tracked segments.

**Limitation ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)):** analysis checks closed windows for the current identity, not all history under the target alias. Foreign or unknown records outside those windows can go undetected. The new ownership decision workflow is not enabled, although the writer rejects overlaps with protected Ledger segments.

**Confirmed runtime limitation (0.9.4-dev.3, EH-072):** the legacy analysis counts target records as `unknown_target_records` without resolving effective foreign Ledger ownership. The approved plan includes the source UUID and a new conflict UUID, not the existing foreign segment UUID. `worker.py::_async_build_write_plan` calls `migrator/ledger.py::assert_exclusive_scope` before operation-start evidence or physical writes, so Archive (and by the shared guard, Delete) cannot clear tracked foreign history. The owner reproduced the Archive rejection after Delete + Keep and reuse of the alias by another entity. The Repair opened correctly; actual Archive was blocked with `Write intersects a protected Ledger segment`. Do not weaken the protection. The agreed 0.9.5 design must resolve target ownership and use explicitly approved whole-segment operations, retain known provenance, and reanalyze between target resolution and source migration. Handle failed old-policy plans without treating them as approval for a changed scope. See [TESTS](../TESTS.md#094-dev3--conflict-repair-hotfix-acceptance) for runtime evidence and remaining tests.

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

LOCK WAIT/CANCELLED and abnormal releases remain visible; routine successful production acquisition/release is suppressed. The live contention diagnostic enables detailed lock traces; CI-only stress testing is quiet. LEDGER APPEND/SKIP/ERROR carry operation context. Trace is diagnostic evidence, not ownership authority.

### Diagnostic tests

Since 0.9.4.2, installed diagnostic Actions are reserved for checks meaningful on a running HA installation. Algorithmic and synthetic regression tests run in CI, outside the custom component ZIP. See [CONTRIBUTING](../CONTRIBUTING.md) for the policy.

`diagnostics_tests.py`, `services.yaml`: administrator-only Action `entity_history_migrator.run_test`, registered while Trace logging is enabled. Run `test: lock_contention` or `test: all` in Developer Tools → Actions. Both exercise the actual shared history lock with bounded synthetic contenders; all returns a one-test summary. Parameters: `hold_seconds` 1–10, `concurrent_tasks` 2–5 (including holder). No history or persistent metadata writes. Run while Migrator is idle: the probe deliberately holds the shared lock. Concurrent runs and busy admission are rejected; a lock busy at the runner check returns SKIP. Unload cancels and drains the run; disabling Trace logging removes the Action.

CI-only `scripts/diagnostic_routines.py` retains all 22 relocated routines: five synchronization (waiter/holder cancellation, exception, 200-operation stress and executor cancellation), five Timeline, four Monitoring and eight Orphanic. Native CI runs them with the actual production functions, isolated JSON stores and synthetic HA interfaces; static CI also executes the Timeline/Monitoring routines. Orphanic tests preserve the real manager, optional Store injection, event-controlled response delivery and fixture-local registries. No live HA or database access. A simulated query failure intentionally emits an expected error log in CI. All former routine names are rejected by the installed Action. The live contention probe is also exercised in CI; the test implementation is shared, not copied.

These tests do not prove physical disk durability, actual database availability, native Repair UI behavior or physical database-write safety. Use native Reload config entry for callback timing. See [TESTS](../TESTS.md) for exact evidence and remaining gaps.

### Live end-to-end diagnostics

`diagnostics_e2e.py`: administrator-only `entity_history_migrator.run_e2e` is available with Trace logging. Set `confirm_test_writes: true` explicitly. Run after an independent database backup, with EHM idle, Counter already loaded and the linked InfluxDB recording Counters. Choose one scenario or all (fourteen; see TESTS). Start with migration_rename before running the full suite. Real registry events and normal Counter state changes drive actual Worker and Orphanic behavior; no artificial Timeline or Ledger mutations.

Each scenario allocates random unique IDs and verifies the absence of existing Registry, State Machine, Timeline, Ledger and physical history before using them. Temporary native Counter instances are added to the existing entity component without creating entries in the persistent Helper collection. Restoration uses the same deleted Registry identity. Database verification compares exact field records (measurement, nanosecond time, non-alias tags, field, type, value and multiplicity); target may additionally receive legitimate new live records. Cleanup uses the ordinary durable deletion approval API and Worker with a reviewed plan covering only allocated aliases, exact half-open record coverage and the existing protection guard. No raw deletion fallback. Keep decisions and subsequent restore/delete retain audit evidence. The test drives the normal approval API, not the native Repair UI. Failed/cancelled scenarios retain fixtures for diagnosis; no cleanup on ambiguous ownership. Global Orphanic Scan/Clear cache and normal Repair projections may change; only fixture IDs are used for Ignore/Unignore and selected Clear. The full suite can be lengthy because configured migration settling and normal Worker scheduling are preserved. No automatic startup test.

## Planned architecture changes

**Full ownership revision not yet implemented.** Standalone Ownership Analysis is introduced in 0.9.5; automatic decision logic and conflict workflows remain deferred. 0.9.0 adds lifecycle tracking; 0.9.1 adds monitoring coverage and Unknown candidate intervals as the foundation. The following sections describe agreed direction and open proposals. Detailed design and implementation require approval. Milestone scope: [ROADMAP](../ROADMAP.md).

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

### 0.9.5 — Ownership analysis and decision rules

Agreed with the owner on 2026-12-08. These rules supersede the earlier 2026-12-06 conflict and Merge eligibility design. The first 0.9.5 build implements standalone read-only Ownership Analysis only, as approved on 2026-12-10. The lifecycle admission, decision, adoption and conflict resolution rules below remain planned and require separate owner approval. Existing automatic migration behavior and metadata schemas are unchanged.

#### Terminology and authority

- **Live Entity:** an entity currently registered and functioning in HA. Registry membership alone does not establish availability; check both the active Entity Registry and State Machine when testing whether an Entity ID is free.
- **Orphaned History:** physical history under an Entity ID with no corresponding current entity. Immediately before a successful HA Rename, the previous target history is orphaned in the normal single-HA-writer model, because HA does not allow simultaneous live entities with the same Entity ID. It may belong to the same identity, another identity, multiple identities, or an unknown owner. This is not a guarantee against external writers.
- **Known:** proven own history relative to the live entity's Registry Entry ID. **Foreign:** proven history of another identity. **Unknown:** ownership cannot be proven. Unknown by itself is not a conflict. The HA Rename has already happened; EHM repairs history, not the Registry rename.
- Timeline remains append-only lifecycle evidence; Ledger is append-only evidence of processed history and its current ownership/location. Backend establishes which physical records actually exist. Read-only Ownership Analysis consults effective Ledger states first for covered scopes, then Timeline with observed monitoring coverage for otherwise unprocessed history. Missing or contradictory ownership evidence is Unknown; a terminated or moved Ledger scope cannot be revived by Timeline fallback. Metadata without physical records does not create a history conflict.
- Return non-overlapping entity/time HistorySegments (physical Entity ID, half-open interval, classification, owner where proven, actual record count and units). No writes or ownership changes in analysis. No per-measurement ownership scopes. Ordinary monitored live history need not be continuously written to Ledger.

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

### 0.9.4 — Ledger ownership transfer

Owner-agreed segment-based model (2026-12-08), implemented in the 0.9.4-dev.1 source candidate; runtime validation remains pending. This replaces the earlier proposal for partial transfers and interval splitting. The first development build is 0.9.4-dev.1, limited to the Ledger refactor and necessary integration with existing workflows. Ownership transfer, new ownership analysis/decision policy and Unknown adoption are deferred to 0.9.5. Adapt existing Rename, deletion/Keep and Restore paths; preserve existing decisions wherever compatible with whole-segment safety. Temporarily disable Merge in both Repairs UI and Worker admission/execution, including queued or stale approvals.

#### Segment identity and snapshots

A segment is an indivisible block of history bounded by one half-open time interval under an original Entity ID. It may contain gaps between samples and multiple measurements. Its UUID and time bounds do not change throughout its lifetime. Operations may act on multiple complete segments, but must not split, join, resize or partially modify an existing segment. Do not offer or execute operations that require such changes. Splitting and joining are deferred indefinitely. Merge means ownership adoption, not joining segments.

The Ledger is append-only. Every new segment row contains a complete snapshot, not a delta. Select the highest valid integer segment revision for a segment UUID to determine its current state, independently of wall-clock ordering. Earlier rows remain audit evidence. Resolve latest state across all owners and locations before filtering by current owner or physical alias; filtering historical rows first can revive obsolete claims.

Proposed segment snapshot columns (the existing InfluxDB representation is retained unless explicitly revised):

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
| `_time` | InfluxDB point timestamp |

Replace `kind` for segment snapshots with `segment_state`. The pair (`segment_id`, `segment_revision`) must be unique; a retry uses the same planned revision and row identity. Reject conflicting snapshots for the same revision and inconsistent revision sequences rather than selecting arbitrarily. Timestamps remain for audit, not revision ordering. Persist assigned IDs and intended revisions in Journal before writes. Keep initialization/schema and operation intent/completion evidence separate from segment snapshots within the same Ledger measurement; exact encoding remains an implementation detail. Preserve recovery protections. No superseded state is needed because segment splitting/joining is out of scope.

#### Segment operations

This table describes the agreed model across 0.9.4 and 0.9.5. Ownership transfer via Merge is not enabled in 0.9.4-dev.1; the future conflict-resolution and Unknown-adoption rules above remain deferred.

| Operation | Effect on the segment snapshot |
|---|---|
| Migration | Change physical location, preserve owner and origin |
| Merge | Change owner, preserving origin and segment UUID; change location only as needed |
| Archive | Change location and state to archived; preserve known provenance |
| Delete | Record verified physical removal with state deleted |
| Keep | No change to owner or location |

Every changed state is appended under the same segment UUID; a transfer of an entire existing segment requires one new owner snapshot rather than separately terminating and recreating that segment. Archived segments are excluded from automatic migration. Deleted segments retain removal evidence; stale Timeline observations must not revive moved, transferred, archived or deleted history. Verify actual database records; record_count alone does not establish content identity.

#### Initial installation and segment creation

On a clean installation, create Timeline baseline, begin monitoring, initialize the empty Journal and initialize the Ledger with its schema/initialization marker only. Do not enumerate historical records or prepopulate segments. Materialize proven history as segments only when relevant work requires it. Ownership Analysis remains read-only: consult effective Ledger claims first, then Timeline/Monitoring for uncovered history, otherwise classify as Unknown. Honor historical Ledger evidence preventing stale claims even when the effective location or owner has changed.

Pre-baseline and monitoring-gap history follow the same Unknown rules. Unknown history left untouched is not registered in the Ledger. In the deferred 0.9.5 ownership workflow, an explicitly approved adoption of Unknown history creates a segment with a UUID and assigns the owner. Never fabricate prior ownership. An unknown-source decline leaves the data untouched and does not create an ownership segment. The precise recording of Archive/Delete outcomes for previously untracked Unknown target history is to be finalized with operation recovery design.

#### Journal and Worker responsibilities

Journal primarily controls Worker admission, scheduling, persisted approvals, precise write plans, progress and recovery; it is not primarily an operation archive or a second ownership authority. Use a distinct operation UUID, shared across Journal and associated Ledger snapshots. Timeline event ID identifies the lifecycle event, not the operation: one event may require several independent operations. A single operation may affect many segments; a segment may be affected by many operations.

Worker obtains current segment states, verifies the physical scope, persists the approved plan and IDs in Journal before writes, performs and verifies the operation, appends the resulting snapshots, then marks completion in Journal. Retry must reuse the persisted identifiers and plan. Do not assume database writes and local storage saves are atomic together. Retain sufficient operation/segment provenance for eventual Operation History and safe Undo eligibility; those UIs and reverse operations remain deferred.

#### Agreed safety rules and remaining implementation checks

- Before any physical write, persist the exact approved plan, operation UUID, affected segment UUIDs, expected previous revisions and planned new revisions. Resume after interruption using the same identifiers and verified physical and Ledger evidence; continue only verifiably safe unfinished steps. Stop on ambiguous or inconsistent evidence. Handle interruptions before, during and after physical writes, Ledger append and Journal completion.
- Use integer `segment_revision` for ordering, not timestamps. New segments start at revision 1. Retries reuse persisted revisions and row identities; prevent duplicate or conflicting rows.
- Keep initialization/schema and operation intent/completion markers separate from segment snapshots in the same measurement. Preserve current recovery protections. The source candidate uses separate marker rows and per-segment copy-count/delete-intent evidence; runtime validation remains pending.
- Before creating a segment, check existing effective and historical evidence, including previous owners and physical aliases. Do not recreate moved or removed claims from stale Timeline observations. Block all operations requiring partial segment changes.

Verify these rules with regression tests, including reload/crash recovery and disposable-bucket data verification. Identify affected incompatible stores and require a reviewed backup/reset procedure before installation. No legacy conversion or automatic destructive reset. Issue #4 terminology changes remain deferred. Source implementation requires explicit build approval.

### 0.9.4-dev.1 — Clean start and limitations

Ledger marker schema 2 and Journal v4 are incompatible with 0.9.3 metadata. Timeline, Monitoring and Orphanic formats are unchanged, but existing Timeline/Monitoring facts and Journal depend on the old active Ledger. Do not mix generations. Use a fresh isolated HA instance and empty disposable test bucket for acceptance. For any later development cutover, stop EHM, confirm no interrupted work, back up the active instance Ledger and EHM Timeline, Journal and Monitoring, and separately approve their coordinated reset. Preserve all history measurements, other instance/archived Ledgers, the HA instance ID and Orphanic Ignore List. Do not remove any files or measurements automatically. No legacy reader or conversion is provided. Native Reset Repair is not implemented in dev.1; the agreed workflow below is retained for later implementation. Actual HA runtime verification is required; passing fixture CI does not authorize production use.

### 0.9.4 — Shared Journal and storage schema validation

Add explicit Journal `module` identification (`migrator`, `orphanic`) to prepare the existing Journal for both modules; no additional persistent file. Orphanic remains a read-only independent auditor in 0.9.4 and does not consult Migrator ownership or Timeline. Its future deletion jobs may use shared Journal/Worker infrastructure without introducing that dependency. No backward-compatibility conversion for old Journal rows.

Give every persistent EHM store an explicit independently versioned schema: Timeline, Journal, Monitoring, Orphanic and database Ledger. Integration version and schema version are distinct; increase schema versions for incompatible format changes. Validate all stores before activating Worker/Orphanic. Incompatible format must block EHM startup and create a native Repair offering explicit owner-approved reset (e.g. **Reset Journal**). Back up affected metadata before recreation; identify dependencies (e.g. Timeline/Monitoring/Journal and Ledger) and outstanding writes before permitting reset. No silent reset, automatic upgrade, legacy readers or destructive database reset. Protect historical measurements and metadata evidence; a reset of Ledger or dependent ownership metadata requires its own reviewed safe scope. Follow [CONTRIBUTING](../CONTRIBUTING.md#development-storage-compatibility-policy). 0.9.4-dev.2 implements the owner-approved independent integer schema scheme and failed-setup Reset Repair.

| Store | Required schema | Encoding |
|---|---:|---|
| Timeline | 1 | HA Store envelope `version` |
| Journal | 4 | HA Store envelope `version`; existing v4 payload validation retained |
| Monitoring | 1 | HA Store envelope `version` |
| Orphanic | 1 | HA Store envelope `version` |
| Ledger | 2 | Initialization field `initialized` |

Using HA's existing integer version avoids adding redundant fields to local stores and preserves compatible data. Each required version is a separate constant in const.py. Compare exact versions: older is incompatible, newer is blocked without reset (downgrade is unsupported). Missing or corrupt ownership evidence does not authorize reset. Inspect raw local envelopes before HA Store loading; legacy Ledger marker inspection is only for reset detection, not a legacy loader.

For incompatible Timeline, Journal or Ledger, review a coordinated reset of Timeline, Journal, Monitoring and active Ledger. Incompatible Monitoring alone can be reset conservatively (recover a session from Timeline facts); Orphanic alone is independent. A compatible Orphanic Ignore List is preserved. Refuse reset on incomplete/ambiguous Journal writes or unresolved Ledger intent markers. The flow is available when setup fails and uses an explicit confirmation, not a loaded Worker. Revalidate exact local bytes, scope, target identity and Ledger export; back up all affected metadata under `/config/ehm_metadata_backups/<timestamp-uuid>/` (original JSON files, annotated CSV Ledger export, manifest), sync and read back before deletion. Delete the exact instance measurement only, verify absence, then remove affected local files and reload. No entity history, HA instance ID or other instance/archived Ledgers are reset. The old ownership evidence is no longer active after a cohort reset; pre-baseline data is Unknown. Partial reset or failed reload requires manual review/restoration from matching backups. The CSV is an export, not an automated restore workflow; retain the independent full DB backup. Concurrent external writes cannot be made atomic with the reset. Runtime acceptance remains required.

### 0.9.x — Serialization and write safety

Retain shared history_lock, existing Worker and per-entity lifecycle jobs; no new parallel engine or dependency graph. Process approved conflict resolutions before automatic Ready migrations; reanalyze after resolution. Preserve Orphanic's independent scanning and existing gate. Unresolved/failed jobs block affected entities, not unrelated Ready jobs.

Before activating write paths, review storage identity and Ledger marker mismatches, approved scope/revision, current Registry, real counts and content, point collision safety, recovery after interrupted writes, and idempotent metadata updates. Verify COPY in an isolated bucket before deletion: all original measurements, fields, values/types, timestamps and tags (except intended alias change), unrelated data unchanged, and no loss from collisions. Counts alone are insufficient (Issue #5). Do not assume database atomicity against external writers. No automatic migration may destroy the live entity's own history. Exact recovery stages and storage identity mismatch handling still require implementation review.

Include actual Ledger measurement name in both initialization and verification TraceLog messages:
```text
LEDGER '_ehm_ledger_<ha_instance_id>' INITIALIZED
LEDGER '_ehm_ledger_<ha_instance_id>' VERIFIED
```
Never publish actual instance IDs in repository evidence.

### Future — Operation History

Common user-facing EHM configuration menu view for Migrator and Orphanic actions, derived from Journal and Ledger as applicable. No new persistent store or duplicate operation log. Show operation time, module, action, original/target aliases, affected intervals/counts, ownership and result. Future Undo actions (especially non-overlapping Merge) may be offered only when current physical data and durable operation evidence permit safe reversal. Orphanic Deletion will need durable shared Journal operation evidence; exact presentation and reverse operations are deferred. Not part of 0.9.4 UI.

### 0.9.x — Build sequence

The owner agreed to separate the Ledger refactor from the new decision policy on 2026-12-08. 0.9.4-dev.1 introduces the segment-based Ledger, revision ordering, shared Journal operation IDs/module, necessary Worker/Repairs adaptations for existing workflows, Ledger trace wording and regression tests; 0.9.4-dev.2 adds independent schema admission and explicit Reset Repair. Merge is disabled. Preserve all agreed ownership decision rules above for 0.9.5, which activates ownership transfer, new Ownership Analysis, target/source decisions and per-identity issue priority only after Ledger validation and explicit approval. 0.9.6 aggregated Repairs remain provisional; aggregation changes presentation only, not the per-identity active issue/decision rule. Orphanic Deletion remains 0.10.x. See [ROADMAP](../ROADMAP.md).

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

### 0.9.4-dev.4 — Review implementation boundary

The owner-approved [source review](REVIEW_0.9.4-dev.3_2026-12-09.md) led to the dev.4 cleanup described in CHANGELOG and TESTS. One Worker and one existing Journal remain; no schema bump. Do not equate this with completion of every review finding: obsolete partial-write recovery UI, full exact-content verification, full-history versus reviewed-range display, automatic archive Ignore registration, and the new ownership/target decision policy remain pending. A safe rejection of EH-072 is intentional. Other Store writers retain their existing implementation; HA Store's possible suppressed save failure should be reviewed separately for Timeline, Monitoring and Orphanic. No source release until CI and owner runtime acceptance.


The 0.9.4 milestone retains the tested dev.4 engine, with the approved 1-second inter-job delay and clarified Clear Scan trace. Future refactoring shall connect the existing clean monitoring-stop routine to HA shutdown, with idempotent serialized teardown and verified durable persistence; keep the 60-second heartbeat. Replace diagnostic sensor and binary sensor polling with state-change notifications and immediate state publication, preserving Worker idle polling and configurable settling delay. These changes are not implemented in 0.9.4. See ROADMAP and TESTS for acceptance and limitations.
