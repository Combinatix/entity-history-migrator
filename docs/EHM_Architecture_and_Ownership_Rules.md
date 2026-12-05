# Entity History Migrator — architecture and history ownership rules

**Date:** 2026-12-04  
**Implemented state:** 0.8.23  
**Planned revision:** 0.9.x  
**Repository:** [Combinatix/entity-history-migrator](https://github.com/Combinatix/entity-history-migrator)  
**Baseline branch:** `feature/orphanic-0.8.0`  
**Documentation checkpoint:** [`5dc056f`](https://github.com/Combinatix/entity-history-migrator/commit/5dc056feed1e19c7d6590458ee9b0e6ddb7703a5)

This document describes the responsibilities of the EHM components, the implemented rules of version 0.8.23 and the agreed direction of the history ownership revision for 0.9.x. It builds on the checkpoints stored in the repository and summarizes the subsequent discussion. Planned behavior is not yet implemented. Open questions are not an approved implementation specification.

## 1. EHM architecture

Entity History Migrator (EHM) is the overarching Home Assistant custom integration containing two functional modules — **Migrator** and **Orphanic** — and shared technical infrastructure.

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

The diagram shows the logical structure. Orphanic Scanner accesses the backend independently, outside Worker. In 0.8.23 Orphanic does not use Worker and cannot delete history. A shared Worker for both modules' history operations is planned with Orphanic Deletion in 0.10.x.

### 1.1 Registry Listener

**Location:** `__init__.py`

Listens to Home Assistant Entity Registry events:

- Create — entity creation.
- Rename — entity renaming.
- Delete — entity removal.
- Restore — restoration of an entity with the same registry identity.

Maintains an auxiliary registry identity cache in RAM. When an entity is removed, it therefore knows its Registry Entry ID even though the entity is no longer in the registry.

Passes relevant lifecycle events to Timeline and creates the corresponding processing requests. In 0.8.23 an ordinary Create updates the cache; it does not create a separate Create event in Timeline or a request to analyze the new entity's history. On detecting the return of the same identity, it records Restore and resolves the original Deletion Repair.

### 1.2 Timeline

**Location:** `migrator/timeline.py`  
**Storage:** `.storage/entity_history_migrator.timeline`

**Answers the question: What happened to the entity, and when?**

A chronological record of actual lifecycle events. It does not record migration progress or physical data movement. In 0.8.23 it contains Rename, Delete and Restore.

Example:

| Time | Registry ID | Event | Entity ID |
|---|---|---|---|
| 10:00 | A | Rename | `sensor.aaa` → `sensor.bbb` |
| 11:00 | A | Delete | `sensor.bbb` |
| 12:00 | A | Restore | `sensor.bbb` |
| 13:00 | A | Rename | `sensor.bbb` → `sensor.ccc` |

Timeline allows us to derive when an entity used a particular Entity ID. Timeline is an immutable record of the past. Completing a migration does not change its historical events.

### 1.3 Journal

**Location:** `migrator/journal.py`  
**Storage:** `.storage/entity_history_migrator.journal`

**Answers the question: What must be done and what is the processing state?**

Records requests, analysis results, user decisions, approved operations and their progress.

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

Journal provides the persistent state necessary to recover unfinished operations after an HA restart; this does not imply automatic retry of every operation in the `failed` state. It separately records approved requests to resolve deleted entity history (`queued`, `review`, `failed`).

### 1.4 Ledger

**Location:** `migrator/ledger.py`  
**Storage:** InfluxDB, measurement `_entity_history_migrator_meta`

**Answers the question: Who owns the history and where is it physically stored?**

Ledger records individual history segments, their owner, time range, physical location and the operations performed on them.

Example of the current view of segments:

| Registry ID | Logical ID | Physical ID | From | To |
|---|---|---|---|---|
| A | `sensor.aaa` | `sensor.ccc` | 08:00 | 10:00 |
| A | `sensor.bbb` | `sensor.ccc` | 10:00 | 11:00 |
| A | `sensor.bbb` | `sensor.ccc` | 12:00 | 13:00 |

In this example, Migrator has already moved all the listed segments under `sensor.ccc`.

Ledger is an append-only record. A new operation adds another metadata record describing the change in the corresponding segment's state. Old records remain for audit.

Ledger is not an independently running process.

### 1.5 Ownership

**Location:** `migrator/ownership.py`

**Answers the question: Which time intervals belonged to a particular entity?**

Derives ownership windows for individual aliases from lifecycle events. It is not a separate store or background task, but computational logic used by Migrator.

The extended ownership evaluation model will be addressed here in 0.9.x.

### 1.6 Worker

**Location:** `worker.py`

**Responsible for actual execution of the work.**

Worker regularly checks Journal, finds processing requests, analyzes history, executes migrations and verifies results.

Current priority order:

1. Approved archival.
2. Approved removal of conflicting history.
3. Approved Merge.
4. Automatic migration in Ready state.
5. Approved resolution of deleted entity history.
6. Analysis of new requests.

Worker polls the queue every 5 seconds. There is a 10-second delay between jobs. The rename settling delay is configurable from 0 to 3600 seconds (default 60). Migrator diagnostics expose Queued, Completed, Skipped and Failed; see the status implementation for their exact counting rules.

Worker is not the sole Ledger writer. Since 0.8.19 it shares a common `history_lock` with Registry Listener, startup reconciliation and Repairs for entire database operations. The lock is not held while waiting for the next job. The existing `worker_lock` continues to protect the Worker lifecycle.

### 1.7 Repairs

**Location:** `migrator/repairs.py`, `orphanic/repairs.py`

Handle communication with the user through the native HA Repairs interface.

Display information about history, record counts, units and resolution options. Pass approved Migrator decisions to Journal.

Worker performs the actual history operations. However, some current Migrator Repair flows may update Ledger metadata when preparing their supporting information.

### 1.8 History Backend

**Location:** `backends/`

Separates Migrator and Orphanic from the specific database technology.

Provides functions for reading history, counting records, copying, deleting and accessing Ledger.

All Flux queries are concentrated in `influxdb_flux.py`. This allows future support for other databases without completely rewriting Migrator.

### 1.9 Orphanic

**Location:** `orphanic/`

An independent detector of historical data whose Entity ID no longer exists in HA.

Has its own Scanner, Ignore List, RAM cache and Repairs.

Scanner is a separate background task. It does not use Worker or examine history ownership. See [Orphanic](ORPHANIC.md) for the authoritative scan, cache, Ignore List, Repairs and navigation rules.

### 1.10 TraceLog

Since 0.8.23, separate SETUP START/DONE and UNLOAD START/DONE (FAILED on a false platform unload result), with monotonic duration in seconds; the separator is at setup start. WORKER START/STOP remain independent. These measure integration callbacks, not the entire HA restart or any background-task shutdown outside the unload callback. Logger settings unchanged.

**Location:** `trace.py`  
**Shared diagnostic log:** `/config/entity_history_migrator.log`

Records events, analyses, operations and results of individual modules. Uses the prefixes `[EHM]`, `[Migrator]` and `[Orphanic]`.

Since 0.8.19, logs LOCK WAIT/ACQUIRED/RELEASED/CANCELLED and LEDGER APPEND/SKIP/ERROR with an operation identifier. Since 0.8.21, routine acquisition and successful release of the production lock are not logged; WAIT, CANCELLED and abnormal releases remain. Diagnostic tests explicitly enable detailed logging, while the stress test reports only a summary. File writes and rotation are synchronized across threads. The trace is not a source of ownership or a basis for automatic migration.

---

### 1.11 Diagnostic tests

**Location:** `diagnostics_tests.py`, `services.yaml`

Since 0.8.20, the administrative Action `entity_history_migrator.run_test` is available when Trace logging is enabled. Since 0.8.21, it accepts `all` or six predefined synchronization tests: `lock_contention`, `lock_cancellation`, `lock_holder_cancellation`, `lock_exception`, `lock_stress`, `executor_cancellation`. Contention parameters remain bounded (1–10 seconds, 2–5 tasks including the holder). Synthetic tasks use the actual shared history_lock and executor, measure waiting and mutual exclusion, and return PASS/FAIL/SKIP/ERROR, durations and a summary. Tests run sequentially; a busy lock causes a test to be skipped. Since 0.8.22, after FAIL/ERROR the remaining tests receive SKIP. The stress test performs 200 operations without individual log lines. Tests perform no database writes or Timeline, Journal or Ledger changes. Concurrent diagnostic runs are rejected; on unload the run is cancelled and tasks are drained. Run tests while Migrator is idle; they do not replace testing actual concurrent database operations. In Developer Tools → Actions, select `entity_history_migrator.run_test` with `test: all` or an individual routine; optional `hold_seconds: 10` and `concurrent_tasks: 2` apply to lock contention. Disabling Trace logging removes the diagnostic Action. Use the native Reload config entry Action to benchmark setup/unload callbacks without restarting Core. See [TESTS](../TESTS.md) for measured results.

## 2. Current rules — 0.8.23

### 2.1 Entity identity

The fundamental rule is that Entity ID is not the entity's actual identity. It is only its name or alias.

The actual identity is the stable `registry_entry_id`.

Renaming therefore changes Entity ID while the registry identity stays the same.

### 2.2 Temporal ownership

An entity owns a particular alias during a specific time interval.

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

Intervals are half-open `[start, stop)`, so a boundary timestamp does not belong to two adjacent intervals simultaneously.

The gap between Delete and Restore is not automatically considered owned by the restored entity.

### 2.3 Automatic migration

On rename, Worker derives the entity's history intervals and uses Ledger to determine where the corresponding data is stored.

Checks source and target history within each interval.

| Analysis result | Decision |
|---|---|
| Source history exists, target window is empty | Ready |
| Unknown target history exists in the checked window | Conflict |
| History has already been demonstrably moved | Do not move again |
| No source history or detected conflict | No source |

During automatic migration, history is first copied, then verified, and only then are source records removed. Ledger records the new physical location.

### 2.4 Conflicts

Current actions:

| Action | Behavior |
|---|---|
| Merge | Combine source and conflicting history |
| Delete | Remove conflicting target history and migrate source history |
| Rename historical data | Archive conflicting history and migrate source history |
| Ignore | Leave both histories unchanged and close the current conflict |

Merge is offered based on evaluated compatibility of units and physical quantities.

**Fundamental limitation:** conflicts are sought only in the analyzed time windows. Foreign history outside them may go unnoticed.

This is the subject of [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2).

### 2.5 Entity Deletion

When an entity is removed, its current ownership interval ends.

If the corresponding option is enabled, a Deletion Repair is created and the user chooses between:

- **Keep historical data** — retain history.
- **Delete historical data** — remove history in proven ownership intervals.

Unknown history must not be deleted during ordinary Entity Deletion. This is a rule of the current ownership model, whose completeness will be reviewed in 0.9.x.

### 2.6 Entity Restoration

If an entity returns with the same Registry Entry ID:

| Status of original Deletion Repair | Behavior |
|---|---|
| Awaiting decision | Automatically close Repair |
| Approved | Respect the decision |
| In progress | Allow completion |
| Completed | No change |
| Failed / Review | Retain for resolution |

Approved deletion may apply only to the relevant history before the original entity removal, not to new data after Restore.

### 2.7 Orphanic

Orphanic identifies physical Entity IDs absent from both Registry and State Machine, excluding the Ignore List. The independent manual scanner is read-only and subject to the global Migrator gate. Detailed classification, gate, cache, storage and UI rules are maintained in [Orphanic](ORPHANIC.md).

---

### Optimization and safety before the ownership revision (0.8.22)

During startup reconciliation, Journal uses a local RAM index by Registry ID. Persistent format is unchanged. For startup Delete checks, positive completion evidence is loaded once per Registry identity; only an existing `deleted` marker and completed Keep/Delete without a Journal request permit skipping reconstruction. Missing or incomplete evidence and read errors retain recovery. The cache is neither persistent nor authoritative for later operations. Archive rechecks Registry and State Machine before writes; external writes are not atomically blocked.

Settings and logger model are unchanged. See [ROADMAP](../ROADMAP.md) for deferred development.

## 3. Agreed rules for 0.9.x

This section represents the new development direction, not already implemented behavior.

### 3.1 New fundamental conflict rule

| Existing history | Decision |
|---|---|
| None | Automatic migration, if needed |
| Demonstrably same Registry Entry ID | Safe automatic merge |
| Different Registry Entry ID | Conflict Repair |
| Unknown ownership | Conflict Repair |

**The existence of a conflict no longer depends on temporal overlap.**

```text
Existing history         Current identity       Decision
──────────────────────────────────────────────────────────────
[ Registry A ]          [ Registry A ]         Automatic*
[ Registry B ]          [ Registry A ]         Conflict Repair
[ Unknown    ]          [ Registry A ]         Conflict Repair

* Only if there is no risk of overwriting or losing data.
```

Each row concerns history under the same target Entity ID. Even temporally separated segments of a foreign or unknown owner constitute a conflict.

The check will run on Create, Rename and Restore, including when there is no source history to migrate.

### 3.2 Ledger as the ownership authority

Keep Ledger in the existing separate InfluxDB measurement.

Do not add metadata to each measurement or create a second persistent copy of Ledger.

In particular, extend the ability to look up history owners by physical Entity ID across all registry identities.

Agreed terminology for a later build ([Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4)): rename `logical_entity_id` to `original_entity_id` (the alias used when the segment originated) and `physical_entity_id` to `stored_entity_id` (the alias under which the segment is currently stored in the database). The existing field names remain implemented. This change is explicitly deferred beyond the next build, with no exact version assigned. Preserve historical metadata, deterministic identifiers and ownership semantics; agree on backward-compatible reading and any persisted schema migration before implementation.

New rules:

- A historical record must not have two owners.
- Unproven ownership means Unknown.
- Keep history does not constitute consent to transfer ownership.
- Restore must not revive ownership that has already ended.
- Unavailable or inconsistent Ledger must not lead to an unsafe database operation.

### 3.3 Serialization of database operations

Rather than an exclusive writer, retain the established architecture with multiple callers and a shared `history_lock` (0.8.19). Worker, Registry Listener, startup reconciliation and Migrator Repairs acquire the lock before preparing or changing Ledger and related history. The entire logical operation, including verification and metadata writes, runs under the lock. The lock survives reload; executor writes must finish before release. Timeline and Journal have their own locks; lifecycle events and rename revision registration are not blocked by a database operation. The lock does not protect against external writers or replace crash recovery. Orphanic scan remains independent and read-only.

Preserve this serialization in 0.9.x while extending ownership rules. Do not introduce a new metadata request queue.

### 3.4 Conflict resolution

Retain the existing History Conflict Repair mechanism. Its UI will be revised as part of aggregated Migrator Repairs (section 3.5); do not create a parallel mechanism.

The following rules still require final decisions:

| Question | Proposed direction |
|---|---|
| Merge with temporal overlap | Disallow |
| Merge foreign history | Explicit ownership transfer |
| Merge unknown history | Explicit acceptance of ownership |
| Ignore | Valid only for the specific evaluated conflict |
| Archival | Preserve audit of history origin |
| Old Ledger | Safe upgrade without loss of evidence |

Ownership transfer requires particular care. If history passes from entity A to entity B, entity A must not later reclaim it.

EHM also cannot prevent the HA InfluxDB integration itself from writing new values under an already used Entity ID. It can detect a conflict and prevent unsafe automatic migration.

### 3.5 Aggregated Migrator Repairs (planned for 0.9.x)

[Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): the current per-entity Repairs create repetitive work when several related entities are removed. The owner reported 12 pending deletion Repairs. The agreed direction is aggregation by problem type, not by entity, with individual and bulk resolution.

Proposed UI, pending detailed approval: one Entity Deletion Repair and a separate History Conflicts Repair, each with a pending count. Reuse native HA and Orphanic selection/navigation where appropriate, including group selection, Select All and explicit subsets. Consider device grouping only where reliable evidence is available. For deletion, allow a shared Keep/Delete decision on selected entries. For conflicts, retain individual details and restrict bulk actions to independently eligible entries; exact conflict categories, Merge/Ignore semantics and archive target selection remain open.

The aggregation must be presentation-only: preserve individual identity/event/revision, approved scope, durable processing, storage identity, ownership checks and outcomes. New or changed entries must not inherit stale approval. Revalidate each entry before approval and execution, preserve restoration behavior and the global Orphanic gate, and retain unresolved or failed items. Close the aggregate Repair only when no unresolved items of its type remain. Upgrade must reconcile legacy per-entity Repairs without losing work or creating duplicate approvals. Exact job admission and UI design require approval before implementation.

---

## 4. Architecture summary

| Component | Main responsibility | Storage / form |
|---|---|---|
| Registry Listener | Lifecycle event detection | RAM (identity cache) |
| Timeline | What happened | HA `.storage` |
| Journal | What needs to be done | HA `.storage` |
| Ledger | Who owns the data and where it resides | InfluxDB |
| Ownership | Ownership interval evaluation | Computational logic |
| Worker | Work execution | Background task |
| Repairs | User decisions | HA UI |
| Backend | Database access | Database interface |
| Orphanic | Orphaned history detection | RAM + persistent Ignore List |
| TraceLog | Diagnostics | Log file |

There is no need to fundamentally redesign EHM architecture. The primary requirements are to unify ownership rules, extend Ledger evaluation and preserve serialization of its database operations.

The exact implementation of the new model and the Merge and Ignore rules are not yet finalized.

### Related documentation

- [Current 0.8.23 handover checkpoint](checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — verified development baseline, results and open tests.
- [History Ownership Revision](https://github.com/Combinatix/entity-history-migrator/blob/5dc056feed1e19c7d6590458ee9b0e6ddb7703a5/docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — detailed 0.9.x design, open questions and test matrix.
- [Previous 0.8.18 checkpoint](https://github.com/Combinatix/entity-history-migrator/blob/8809036e4dc8cda8b92b024619ff202c98f88c2c/docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — implemented baseline, historical tests; the original roadmap has been superseded.
- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) — ownership conflicts on Entity ID reuse.

**Document maintenance:** Follow [CONTRIBUTING](../CONTRIBUTING.md); milestone scope is maintained in [ROADMAP](../ROADMAP.md).
