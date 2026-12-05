# Entity History Migrator — architecture and history ownership rules

**Implemented:** 0.8.23 · **Planned revision:** 0.9.x · **Updated:** 2026-12-05

Sections 1–2 describe current behavior; section 3 describes the agreed direction and unresolved design. See [ROADMAP](../ROADMAP.md) for milestones and [TESTS](../TESTS.md) for verification.

## 1. EHM architecture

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

### 1.1 Registry Listener

`__init__.py` listens for Entity Registry create, update and remove events. It maintains a RAM cache of Entity ID, stable Registry Entry ID and ownership start so deletion can be recorded after the entry disappears.

- Rename: append lifecycle event and register a Journal revision.
- Delete: append event, close active migration work, reconcile Ledger metadata and optionally create a Deletion Repair.
- Ordinary Create: update cache; no Timeline Create event or history analysis.
- Restore of the same identity: append Restore; reconcile the previous Deletion Repair (section 2.6).

Startup reconciles known identities using Registry timestamps and the last Timeline event. It cannot reconstruct intermediate renames while unloaded; deleted entries without a known Timeline are not reconciled by this path.

### 1.2 Timeline

**Location:** `migrator/timeline.py`  
**Storage:** `.storage/entity_history_migrator.timeline`

Append-only lifecycle events (Rename, Delete, Restore). Stores identity, alias and time boundaries, not processing state or physical data movement.

Example:

| Time | Registry ID | Event | Entity ID |
|---|---|---|---|
| 10:00 | A | Rename | `sensor.aaa` → `sensor.bbb` |
| 11:00 | A | Delete | `sensor.bbb` |
| 12:00 | A | Restore | `sensor.bbb` |
| 13:00 | A | Rename | `sensor.bbb` → `sensor.ccc` |

Migration does not rewrite lifecycle events.

### 1.3 Journal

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

Journal supports restart recovery; failed writes are not automatically retried. Separate deletion requests (`queued`, `review`, `failed`) are keyed by storage identity and event ID. Rename revisions are not yet bound to storage identity (FUT-003 in TESTS).

### 1.4 Ledger

**Location:** `migrator/ledger.py`  
**Storage:** InfluxDB, measurement `_entity_history_migrator_meta`

Append-only database metadata for a registry identity's history segments: logical alias, physical alias, time range, record count and operation state. Lookup is per Registry Entry ID; cross-identity ownership is not yet resolved.

Example of the current view of segments:

| Registry ID | Logical ID | Physical ID | From | To |
|---|---|---|---|---|
| A | `sensor.aaa` | `sensor.ccc` | 08:00 | 10:00 |
| A | `sensor.bbb` | `sensor.ccc` | 10:00 | 11:00 |
| A | `sensor.bbb` | `sensor.ccc` | 12:00 | 13:00 |

Migrated segments retain their original logical alias; their current physical alias is `sensor.ccc`. The latest tracked state is selected per exact start/stop interval. `deleted_removed` prevents replay from reviving removed history. Archived history is audit metadata, outside tracked segments. Ledger is passive; it has no background task.

### 1.5 Ownership

`migrator/ownership.py` derives alias intervals from lifecycle events. It is computational logic, not a store or task. Cross-identity evaluation is planned for 0.9.x.

### 1.6 Worker

**Location:** `worker.py`

Worker claims Journal jobs, analyzes history, executes writes and verifies counts. Priority:

1. Approved archival.
2. Approved removal of conflicting history.
3. Approved Merge.
4. Automatic migration in Ready state.
5. Approved resolution of deleted entity history.
6. Analysis of new requests.

Idle poll: 5 s; inter-job delay: 10 s; rename settling delay: 0–3600 s (default 60). Diagnostics in `migrator/status.py` count revisions, not windows: Queued and Failed count current revisions; Completed and Skipped count retained terminal entries (Skipped = ignored + no_source). Queued excludes unresolved conflicts.

Worker, Registry Listener, startup reconciliation and Repairs share a reload-stable `history_lock` for history operations, including verification and Ledger writes. Executor mutations drain before lock release on cancellation. Timeline and Journal have separate locks; lifecycle recording can continue during history work. `worker_lock` protects Worker lifetime. No lock is held merely while waiting for the next job. This does not protect against external writers or replace crash recovery.

### 1.7 Repairs

`migrator/repairs.py`, `orphanic/repairs.py` implement native HA Repairs. Migrator displays counts, units, ranges and actions, and records approved decisions in Journal. Worker executes history writes; deletion-plan preparation may also write Ledger metadata under the history lock. Orphanic uses its own scan and Ignore List.

### 1.8 History Backend

`backends/` defines database-neutral read, count, copy, delete and Ledger operations. `influxdb_flux.py` implements Flux and the InfluxDB v2 delete API. The linked HA config entry supplies connection settings; the storage identity is a hash of URL, organization and bucket. Setup checks bucket availability, not every write permission. Other backends require implementations and testing.

### 1.9 Orphanic

`orphanic/` owns the independent, read-only Scanner, RAM inventory, persistent Ignore List and Repairs. It neither uses Worker nor evaluates ownership. See [Orphanic](ORPHANIC.md) for classification, scan gate, storage and navigation.

### 1.10 TraceLog

`trace.py` emits HA debug messages and, when enabled, UTC-stamped file output to `/config/entity_history_migrator.log`. Prefixes: [EHM], [Migrator], [Orphanic]. File output and HA debug logging are independent; writes and rotation share a thread lock across reloads. Rotation threshold: 2 MiB, one previous file; trace I/O failures are logged.

SETUP/UNLOAD START/DONE report monotonic callback duration; UNLOAD FAILED indicates false platform unload. A separator marks setup start. WORKER START/STOP are separate. Callback times exclude Core restart and background shutdown outside the callback.

LOCK WAIT/CANCELLED and abnormal releases remain visible; routine successful production acquisition/release is suppressed. Diagnostic runs enable detailed lock traces except stress summaries. LEDGER APPEND/SKIP/ERROR carry operation context. Trace is diagnostic evidence, not ownership authority.

### 1.11 Diagnostic tests

`diagnostics_tests.py`, `services.yaml`: administrator-only Action `entity_history_migrator.run_test`, registered while Trace logging is enabled.

In Developer Tools → Actions, run `test: all` or one of `lock_contention`, `lock_cancellation`, `lock_holder_cancellation`, `lock_exception`, `lock_stress`, `executor_cancellation`. Contention parameters: `hold_seconds` 1–10, `concurrent_tasks` 2–5 (including holder); optional example 10 and 2. Stress executes 200 operations.

Uses the actual shared lock and synthetic executor work; no history or persistent metadata writes. Runs sequentially, returns PASS/FAIL/SKIP/ERROR and durations. Reject concurrent runs or a lock busy at admission; skip tests if the lock is busy later, or after FAIL/ERROR. Unload cancels and drains the run; disabling Trace logging removes the Action.

Run while Migrator is idle. Use native Reload config entry to measure callbacks. See [TESTS](../TESTS.md) for results; synthetic synchronization tests do not establish database-write safety.

## 2. Current rules — 0.8.23

### 2.1 Entity identity

`registry_entry_id` identifies an entity; Entity ID is a time-dependent alias. Rename changes the alias, not the identity.

### 2.2 Temporal ownership

The model attributes an alias to an identity over a time interval. Missing initial ownership boundaries in legacy events can fall back to the Unix epoch; this does not independently prove ownership.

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

Intervals are half-open `[start, stop)`; the Delete–Restore gap is unowned. Open intervals have no stop until closed.

### 2.3 Automatic migration

Worker derives closed intervals for the current identity and resolves physical locations through Ledger. It skips removed segments and treats segments already stored under the target alias as trusted.

| Analysis result | Decision |
|---|---|
| Unknown target records in any checked window | Conflict (even with zero source records in that window) |
| Source records, no detected conflict | Ready |
| No source records or detected conflicts | No source |

Ready copies each planned source interval, checks source/target field-record counts, deletes the source, checks remaining counts and records the new physical location. Recovery may recognize an already completed copy/delete by counts. Counts do not establish value, field or tag equality, absence of point collisions, or protection against external writers.

The Flux COPY changes `domain` and `entity_id`, preserves timestamps and specifies `tagColumns: ["domain", "entity_id"]`. Preservation of other source tags requires verification; do not assume it. DELETE selects physical ID and time range.

### 2.4 Conflicts

Current actions:

| Action | Behavior |
|---|---|
| Merge | Combine source and conflicting history |
| Delete | Remove conflicting target history and migrate source history |
| Rename historical data | Archive conflicting history and migrate source history |
| Ignore | Leave both histories unchanged and close the current conflict |

Merge unit check: a known unitless current entity is exempt; otherwise identical units or units sharing a HA conversion class are accepted. This check does not convert values or establish collision safety. The current Merge write path requires positive aggregate source and conflict counts; a conflict-only window may occur within a plan.

**Limitation ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)):** analysis checks closed windows for the current identity, not all history under the target alias. Foreign or unknown records outside those windows can go undetected. The Ledger does not yet resolve competing identity claims.

### 2.5 Entity Deletion

Deletion closes the current interval and migration revision. The listener records metadata; it does not delete history. If enabled (off by default), a Deletion Repair offers Keep historical data or Delete historical data. Delete targets tracked ownership intervals before the deletion event, not all history under an alias. Unknown and archived history must remain untouched. The ownership model's limitations still apply.

### 2.6 Entity Restoration

A return of the same Registry Entry ID opens a new interval. The corresponding unapproved Deletion Repair closes automatically only when the exact Delete–Restore pair exists, no admitted Journal request remains and Ledger confirms no pending decision. A completed decision is final; a leftover issue may close. Queued, review, failed or interrupted decisions remain actionable. If Ledger cannot be read, retain the Repair.

Respect already admitted approvals within their pre-deletion scope; restoration must not delete new history. Stale confirmation cannot admit a new decision after restoration.

### 2.7 Startup reconciliation and archive safety

Journal reconciliation indexes entries by Registry ID in RAM. Startup deletion checks load completion evidence once per identity; skip reconstruction only with a recorded deleted marker, completed Keep/Delete and no outstanding request. Missing or incomplete evidence retains recovery; read failures do not establish completion. Persistent formats are unchanged.

Archive rechecks the proposed ID against Registry and State Machine before archive writes and target deletion. External changes during database calls are not atomically blocked.

See [Orphanic](ORPHANIC.md) for scanner behavior.

## 3. Agreed rules for 0.9.x

Planned behavior; not implemented. Proposed details require approval.

### 3.1 New fundamental conflict rule

| Existing history | Decision |
|---|---|
| None | Automatic migration, if needed |
| Demonstrably same Registry Entry ID | Automatic migration/merge only when safe |
| Different Registry Entry ID | Conflict Repair |
| Unknown ownership | Conflict Repair |

Check all relevant existing history under the target Entity ID on Create, Rename and Restore, including zero-source cases. Foreign or unknown ownership is a conflict regardless of temporal overlap. Same identity alone does not permit overwriting or losing records.

### 3.2 Ledger as the ownership authority

Keep the separate database-only Ledger. No per-sample identity metadata or second persistent copy. Extend lookup by physical Entity ID across registry identities; any RAM cache must be derived, invalidatable and storage-scoped.

- One record cannot have two owners; unproven or ambiguous ownership is Unknown.
- Keep is not consent to transfer ownership; Restore cannot revive ended or transferred ownership.
- Missing or inconsistent Ledger must not authorize unsafe writes.
- Preserve historical evidence and deterministic IDs. Design backward-compatible reading, interval splitting, transfer, archive and tombstone semantics before implementation. Legacy epoch fallback cannot by itself prove ownership.

[Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4): proposed field rename `logical_entity_id` → `original_entity_id` (alias at origin), `physical_entity_id` → `stored_entity_id` (database location). Existing names remain in use. Deferred beyond the next build; version and schema migration require approval.

### 3.3 Serialization of database operations

Retain the shared `history_lock` described in section 1.6; no sole-writer refactor or new metadata queue. Keep Orphanic scans independent. Design durable lifecycle jobs, storage identity binding, revision checks, revalidation and recovery for the new model.

### 3.4 Conflict resolution

Extend existing Conflict Repairs (section 3.5), not a parallel mechanism. Open proposals:

| Question | Proposed direction |
|---|---|
| Merge with temporal overlap | Disallow |
| Merge foreign history | Explicit ownership transfer |
| Merge unknown history | Explicit acceptance of ownership |
| Ignore | Valid only for the specific evaluated conflict |
| Archival | Preserve audit of history origin |
| Old Ledger | Safe upgrade without loss of evidence |

Prevent duplicate or revived ownership after transfer. Resolve exact overlap/point-collision and unit-conversion policy, Ignore scope, legacy evidence, archive and recovery before implementation. EHM cannot prevent HA's InfluxDB integration from writing new samples under a reused alias.

### 3.5 Aggregated Migrator Repairs (planned for 0.9.x)

[Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Repairs by problem type; support individual and bulk decisions.

Proposed UI: separate Entity Deletion and History Conflicts issues with pending counts. Reuse native group navigation, Select All and explicit subsets; consider device grouping only with reliable evidence. Offer Keep/Delete for selected deletion entries; bulk conflict actions only for independently eligible entries. Conflict categories, Merge/Ignore and archive mapping remain open.

Aggregate presentation only. Preserve per-identity/event/revision decisions, storage identity, approved scope, durable processing and individual outcomes. Revalidate each entry before approval and execution; new or changed entries cannot inherit approval. Preserve restoration, global scan gate, unresolved and failed items. Close only when none remain. Upgrade must reconcile legacy per-entity Repairs without losing work or duplicating approvals. Detailed UI and job admission require approval.

### Related documentation

- [Current 0.8.23 handover checkpoint](checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — verified development baseline, results and open tests.
- [Historical ownership checkpoint](checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — acceptance matrix and earlier design; its sole-Worker-writer proposal is superseded by section 3.3.
- [Historical 0.8.18 checkpoint](checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — superseded roadmap and earlier baseline.
- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) — ownership conflicts on Entity ID reuse.

**Document maintenance:** Follow [CONTRIBUTING](../CONTRIBUTING.md); milestone scope is maintained in [ROADMAP](../ROADMAP.md).
