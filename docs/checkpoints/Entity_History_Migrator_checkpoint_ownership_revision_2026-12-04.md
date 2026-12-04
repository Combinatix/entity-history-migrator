# Entity History Migrator — checkpoint: history ownership revision before 0.9.x

**Date:** 2026-12-04  
**Baseline version:** 0.8.18 (feature branch, test build)  
**Repository:** Combinatix/entity-history-migrator  
**Branch:** feature/orphanic-0.8.0  
**Issue:** [#2 — Migrator: detect historical data belonging to another registry identity on Entity ID reuse](https://github.com/Combinatix/entity-history-migrator/issues/2)

This checkpoint is the current starting point for continued development. It supersedes the roadmap and planning sections of the [previous checkpoint](Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md); its description of the implemented version, historical tests and other approved principles remain valid unless explicitly changed below. The original Orphanic Deletion proposal moves to 0.10.x and will be reassessed after the Ledger revision. Saving this checkpoint does not authorize a code change or build.

## 1. Baseline state and evidence

| Item | Value |
|---|---|
| Source build 0.8.18 | e90ef856864a67016b0f51d89583c319cff709e9 |
| Last documentation HEAD before this checkpoint | 8809036e4dc8cda8b92b024619ff202c98f88c2c |
| Tree before this checkpoint | e7ccc3c067560dcff25d298e68620c0a06dbb5a4 |
| Last evidenced main version | 0.7.13 |
| Source build CI | [47330081970](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970), validate and native-ha-compatibility PASS |
| Runtime | 0.8.17: user confirmed Restoration and navigation; 0.8.18: working General settings; newly reported Issue #2 problem |

- [Test Register](../../TESTS.md), [CHANGELOG](../../CHANGELOG.md), [source build](https://github.com/Combinatix/entity-history-migrator/commit/e90ef856864a67016b0f51d89583c319cff709e9).
- Feature branch HEAD and manifest 0.8.18 were verified when creating this document. Information on past tests and main comes from the previous checkpoint, not a newly repeated runtime test.
- No changes to Python, manifest, translations, storage, database or release. No merge to main.

## 2. Issue #2: why a revision is needed

The user deleted counter.aaaa3, chose Keep history in Deletion Repair, created a new entity counter.aaa and renamed it to counter.aaaa3. The user expects a different registry_entry_id. No Conflict Repair appeared. Grafana can display earlier and new history as a single series without warning.

Verified code state in 0.8.18:
- worker.py::_run_analysis checks unknown target ID history within closed intervals of the analyzed registry identity; it does not search all other relevant target intervals. A zero source can produce no_source if no conflict exists in the checked windows.
- Timeline contains rename/delete/restore, not a general create lifecycle event. Create handling in __init__.py updates registry identity cache, records possible restore and resolves the old Deletion Repair, but does not initiate ordinary analysis of a new entity.
- Journal is tied to latest_rename_revision, including claim, approval, current entries and reconciliation. Adding a single new query to Worker is insufficient.
- Ledger is an append-only record in InfluxDB. list_ledger_entries(registry_entry_id) reads one identity. latest_segment_states selects the state of an exact start/stop interval; archive is audit outside tracked history, deleted_removed protects against revival of an interval. ensure_ledger adds baseline/observed and reconstructs previously completed operations. Deletion uses current physical locations of that identity's tracked intervals.
- Worker, setup/registry deletion and deletion-plan preparation in Repairs can currently write Ledger metadata. There is no single writer.
- Worker Merge supports conflict-only windows with zero source, but current write plan and replay assume the original model. Synthetic windows cannot be added and assumed safe without an audit.
- InfluxDB copy preserves timestamp and changes domain/entity_id; delete selects physical ID and time range. Records have no native registry_entry_id tag from EHM. Field-record count is not HA state measurement count.
- Orphanic compares physical IDs against Registry (including disabled) and State Machine and ignores ownership. An active ID is not an orphan even if it contains foreign history. This is not an Orphanic bug.

**Evidence limitation:** the reproduction scenario is user-reported; exact registry IDs, timestamps, actual counts, Journal/Timeline/TraceLog and DB contents for this case have not yet been verified. The cause of the particular test is a hypothesis supported by code; the algorithmic gap described above is verified in source code. Do not attribute an unverified claim to historical agreements that Keep or Ignore authorizes a different future entity to take ownership of history.

## 3. Approved 0.9.x direction

### 3.1 One overarching rule

On Create, Rename and Restore, evaluate relevant existing history, especially all data under the target physical Entity ID before the beginning of its current ownership interval. Detection scope is not limited to source migration time windows.

| History state | Result |
|---|---|
| Demonstrably same registry_entry_id | Automatic migration/merge of own history, only when safe |
| Demonstrably different registry_entry_id | Conflict Repair |
| Unknown or ambiguous ownership | Conflict Repair; must not be automatically accepted as own |
| No target history | Ordinary automatic migration of own history, or no_source |

Unknown or foreign history must not be automatically merged with own history without warning. This also applies to temporally non-overlapping data: Grafana uses physical ID, not stable Registry ID. A conflict does not depend on source record count. Actual temporal overlap is an additional safety problem because writing the same point may overwrite values. Even matching identity does not authorize overwriting existing data.

### 3.2 Fundamental ownership rules

1. Stable registry_entry_id is the entity identity; Entity ID is a time-valid alias. Do not transfer ownership merely through an alias match.
2. Timeline records immutable lifecycle facts; Rename closes the old and opens the new interval, Delete closes the interval, Restore of the same identity opens a new one. The gap between Delete and Restore is not owned merely because the ID was restored.
3. Use exact half-open intervals [start, stop), UTC; for an open interval define a safe end during operation. Distinguish logical alias/interval, physical data location and current owner. History can be moved under another alias without changing timestamps.
4. Ledger is authoritative evidence of proven ownership and physical location. One historical record must not have two owners. Conflicting Ledger claims do not prove ownership; they require conservative evaluation.
5. Keep history retains the original entity's history; it does not mean consent to transfer to a future identity. Respect earlier completed or approved operations within their specific scope rather than deriving a global exception from them.
6. Restore of the same identity must not automatically revive previously removed or transferred ownership. Preserve the 0.8.17 rule: unapproved Deletion Repair closes on an exact Delete–Restore pair; already admitted queued/review/failed and interrupted Ledger decisions remain respected; they never delete post-delete/post-restore data.
7. Automatic operations are limited to proven own history. Destructive actions only within user-approved and revalidated scope. If ownership cannot be safely separated, do not perform a destructive operation.
8. Do not write based on a stale plan; verify identities, current revision, storage identity, scope, capability, counts and collision risk before writing, copy verify before source delete, subsequent verification and durable recovery state. Counts alone do not prove full content equality or absence of collisions.
9. Migrator cannot guarantee that HA InfluxDB integration will not meanwhile write new states under a reused ID. The goal is to detect the conflict, not enlarge it through automatic migration, and resolve it safely, not guarantee atomic control of all external writes.

### 3.3 Ledger: approved architecture

Ledger will remain exclusively in the corresponding history database, without a second persistent copy in HA. An optional RAM cache must be derived, invalidatable and scoped to storage identity. Timeline and Journal remain in HA .storage. Ledger is a passive record, not an agent, separate thread or scheduler.

EHM records ownership at lifecycle events and changes of physical location/owner, not as a new attribute of every measurement. Native HA InfluxDB integration writes measurements; do not require its patch, a helper for every sensor or a registry_entry_id tag on each point. Metadata size should grow primarily with the number of events/segments/operations, not samples.

Conceptual view (not a completed schema):
- storage identity (database context), registry_entry_id, logical_entity_id, physical_entity_id, start, stop (open or closed interval depending on design), ownership and operation state, event/operation ID and audit time.
- Queries by registry identity and physical Entity ID across identities. Actual historical records in a scope that is not reliably assigned are unknown. Do not prove ownership merely by creating a metadata row.
- Separate audit of past facts, current view of owner and location, explicit transfers and removals. Ensure unambiguous idempotent reconciliation and prevent revival of old ownership claims. Exact representation of interval splitting, transfer/archive, tombstones and open intervals is not yet approved.
- Ledger must be available and reliably verified before history mutation. Unknown/legacy/missing Ledger is not a reason to automatically accept history. Preserve older metadata and Timeline as evidence, audit their actual scope; no automatic deletion or blanket rewriting of history.

### 3.4 Worker: sole Ledger writer

| Component | Responsibility |
|---|---|
| Timeline | Lifecycle facts (HA .storage) |
| Journal | Durable requests, decisions, state and recovery (HA .storage) |
| Worker | Analyses, history mutations and all Ledger writes |
| Ledger | Authoritative evidence of ownership and physical location in the database |
| Repairs | Read-only supporting information, explicit decisions → Journal |
| Backends | DB-neutral contract; all concrete Flux queries inside backend |

Setup/reconciliation and registry handlers should pass the need for changes to Worker instead of directly writing metadata; Repairs may read Ledger but must not change it during plan construction. Preserve sequential executor and lifetime lock across reloads, waiting for in-flight writes on cancellation, explicit approval and recovery. First design the exact durable evidence of Create/Restore and metadata work, ordering and dependency gate, retry and new journal schema. Do not confuse EHM's sole writer with protection against all external database writers.

### 3.5 Conflict Repair — shared workflow

Preferred direction: extend existing HistoryConflictRepairFlow rather than introduce a parallel set of dialogs or new module. **Historical data exists** is a proposed suitable title/message, not a final approved translation or issue ID. Display own/foreign/unknown history, scope and time ranges, counts (measurements vs records), units and explanation of whether source migration is also required. Create may have only target history.

| Action | Semantics / open conditions |
|---|---|
| Merge | Explicit acceptance of conflicting history if safe; decide when to offer it. Review physical quantity/unit compatibility, actual temporal overlap and point collisions, ownership transfer and recovery. Preliminary conservative proposal: disallow temporal overlap. |
| Delete | Remove only explicitly approved foreign/unknown portion, then migrate own history if needed. Protect own/live data and correctly update original Ledger claims. |
| Rename historical data | Archive conflicting scope under an unused ID, copy verify before removal. Audit origin, new physical alias and subsequent restoration of original owner; exact archive ownership semantics remain open. |
| Ignore | Changes neither data nor ownership. Preliminary proposal: apply decision only to the specific evaluated conflict; analyze again on a new identity/ID change. Approval duration, recheck, gate and possible prohibition of Ignore not yet agreed. |
| Keep history | Separate Deletion Repair, retains original history, not consent to Merge. |

The user explicitly approved the simple same/different/unknown identity decision rule, DB-only Ledger and sole Worker writer. Detailed rules for offering Merge, Ignore and transfer/archive are not finally agreed. No automatic destructive repair.

## 4. Code impact and proposed 0.9.x stages

| Location | Expected change, not yet implemented |
|---|---|
| __init__.py + migrator/timeline.py | Create and Restore as relevant lifecycle/revision events; startup reconciliation and missed events; durable evidence, dedup and identity cache; no direct Ledger writes. |
| migrator/ownership.py | Determine relevant own, foreign and unknown intervals across identities and physical IDs, respect gaps, moved data and ambiguous legacy evidence. |
| migrator/journal.py | Revise job lifecycle beyond latest_rename_revision; identity, event/revision, approved snapshot, supersession, retries, recoverable writes, storage compatibility. |
| migrator/ledger.py | Global lookup/reconciliation, ownership without double claims, transfer/delete/archive, immutable audit rows, legacy replay without reviving expired claims. Read-only planning for UI. |
| backends/base.py, influxdb_flux.py | Backend-neutral lookup of physical intervals and claims, exact predicates, counts and collision checking; review half-open boundaries and timestamp precision. |
| worker.py | Sole Ledger writer; change analysis and Ready/Merge/Delete/Archive as well as deletion/restore workflows, target-only windows, idempotent recovery, plan validation and possible multi-identity metadata operations. |
| migrator/repairs.py, root repairs.py, strings/translations, config_flow | Reuse dialogs and dispatch; audit bulk/individual resolutions, stale UI and wording, native HA UI. |
| migrator/status.py, diagnostics.py, sensor.py | Check current revision counts and gate for new jobs and conflicts; retain IDs. |
| orphanic/ | Detection algorithm unchanged. Preserve global gate, RAM cache and independence; no actual deletion in 0.9.x. Verify extended Migrator gate covers the new processing/repair state. |

Proposed sequence (approve specific build numbers and changes separately):
1. Finalize rules and decide open questions. Reproduce #2 with anonymized TraceLog, Timeline, Journal and DB counts, verify current ownership model and known edge cases.
2. Design and test authoritative Ledger model, query/interval contract and compatibility with current stored data. Establish safe legacy upgrade and recovery; approve format before implementation.
3. Ensure Worker-only metadata writes and lifecycle/job bookkeeping; startup and reload ordering, gate. No history write in an unverified transitional state.
4. Introduce detection of all relevant conflicts on Create, Rename, Restore, including target-only history and same identity. No unapproved destructive operation.
5. Adapt existing Repair flows and all write/resolution workflows. Resolve cross-identity Ledger changes, live data protection and restart after each operation phase.
6. Regressions and real tests in disposable bucket, only then consider #2 resolved. Before next milestone verify that no functional change can violate the fundamental ownership rule.

## 5. Open questions before implementation

- How to prove ownership of older data without Create metadata or with missing lifecycle events; legacy EPOCH fallback must not claim all older history without proof. How to reconstruct valid state if mutually incompatible Ledger claims exist. Whether and how to perform a one-time read-only check of existing active IDs without automatically changing user data or overwhelming DB/Repairs.
- How to normalize time interval boundaries and detect collisions (interval overlap versus actual overlapping points/fields); how to allow Merge for compatible units, especially when units require conversion. No silent conversion or overwrite.
- How to transfer ownership from original identity to new one without double ownership on failure between data/metadata writes; how archive, accepted history and deletion affect later Restoration of original entity. Distinguish immutable audit and current ownership.
- How to persistently record open intervals, Create/Restore/rename job revision, snapshot and storage identity; compatibility of existing .storage keys/versions, Ledger measurement and deterministic IDs. Exact schema design not approved.
- Semantics of Ignore, earlier Merge/Keep/Ignore, new analysis after changes and Orphanic blocking; approval scope on a new registry change. Do not treat old decisions as unlimited permission.
- How to handle partial write, ambiguous ownership, DB outage, stale plan, failed migration recovery, events lost while offline, rapid Create → Rename → Delete, race with external writer. Ensure metadata is not retrospectively reconstructed as ownership without evidence.
- How to keep DB query costs reasonable on large buckets; prefer targeted lookups and possible RAM cache, not per-record metadata or another persistent Ledger.

## 6. Minimum 0.9.x test matrix

All new tests listed here are planned, not already performed.

| Test | Expectation |
|---|---|
| Keep → new identity → rename to earlier ID, including zero source | Conflict Repair, no automatic migration of foreign history |
| Create directly on previously used ID, unknown/foreign | Conflict Repair |
| Own rename-back A → B → A and multiple intervals | Safe automatic migration of own history, no false foreign conflict |
| Same-ID Restore, unowned gap, foreign data in gap | Own history recognized, gap/foreign data evaluated separately; 0.8.17 Deletion Repair rules preserved |
| Foreign/unknown history before, within and between own intervals | Detection even without temporal overlap, no automatic adoption |
| Conflict with zero source migration | Correct dialogs, Merge/Delete/Archive according to approved policy, never accidentally delete source = target |
| Merge with incompatible unit or collision | No unsafe write; Merge availability according to approved policy |
| Transfer, archival or removal of original owner's history → its Restore / Delete | No double or revived claims, no impact on unrelated history |
| Ignore/Keep and new revision/identity | No propagation of a global exception, respect specific decision |
| Legacy .storage/Ledger, old completed journal rows, missing claims, conflicting claims | No automatic appropriation of unknown data; no loss of audit history |
| DB unavailable, bucket change, disabled writes, invalid scope | Fail closed, non-destructive outcome |
| Rapid lifecycle changes, reload, stale Repairs, approval, crash after individual copy/delete/metadata steps | Revalidate, recovery without double ownership, protect current data |
| Existing Migrator Delete/Keep/Restore, conflicts, diagnostics and Orphanic gate/navigation/cache | No unapproved regression |

Preserve existing static and native HA tests, add isolated interval/ownership/plan tests and real DB tests checking timestamps, values, fields, measurements, tags, counts and Ledger evidence. Verify scope across multiple domains and similar IDs. Disposable bucket first, never on production without backup. Static PASS does not prove safety of a real destructive operation.

## 7. New approved roadmap

| Version | Scope |
|---|---|
| 0.8.18 | Source baseline; no further build approved |
| 0.9.x | Ownership revision, authoritative DB Ledger, Worker-only Ledger writes, detection and resolution of Issue #2, regressions |
| 0.10.x | Provisionally Orphanic Deletion, shared Worker for history mutations, safety and runtime tests |
| 1.0.0 | First stable public release only after completion and verification of both modules including Orphanic Deletion |
| 1.x | Maintenance and incremental improvements |
| 2.0.0 | Reference Inspector, independent third module/HA Device; not required for 1.0.0 |

### 0.10.x — deferred Orphanic Deletion proposal

Earlier plan in section 6 of previous checkpoint is deferred to 0.10.x, not cancelled. It is a planning baseline, not implementation authorization. Reaudit first after ownership/Ledger changes, especially how to record consequences of explicit orphan deletion in authoritative Ledger without Orphanic gaining direct access to Migrator's internal structures. Worker should perform history mutations for both modules; Orphanic scan remains a separate read-only task, not a Worker job. Migrator priority, global gate, no per-ID protected set without new agreement.

Retain existing native UI, explicit checked IDs, warning before Submit without additional confirmation dialog per previous agreement, revalidation of Registry/State Machine/Ignore List/storage/capabilities/counts/gate before every exact-ID delete, verify zero, per-ID outcomes and final rescan through a safe independent path. No wildcard/prefix deletion or auto-replay of a destructive queue. RAM queue, pause/abort, durable audit, approval scope on data changes and Keep/Ignore versus Orphanic Delete remain open before 0.10.x. When changing rules, account for Ledger and release criteria; no functional Orphanic Delete in 0.9.x.

### 1.0.0 / 2.0.0

Public stable only after verifying 0.9.x and 0.10.x; release hardening, upgrade/safety documentation, test register, packaging and user approval. Main merge, tag/release and possible HACS publication only after separate explicit approval. Reference Inspector: original proposal in section 7 of previous checkpoint remains valid; detection of broken entity references in HA configuration, read-only discovery, explicitly approved repairs, no automatic blanket rewrite.

## 8. Before starting the next build

Verify current branch HEAD, load this checkpoint and exact relevant sources, agree detailed ownership rules and first-stage design. Explicit approval of checkpoint and roadmap is not approval of implementation, new build, version, code commit, merge or release. Preserve English UI, native HA selectors, existing entity/device unique IDs, backend abstraction, minimal sensible file structure and shared TraceLog. Do not change existing features outside approved scope. Do not publish private logs, .storage exports or tokens.

**Immediate next step:** finalize proposed Merge/Ignore rules, authoritative Ledger and cross-identity recovery; verify Issue #2 reproduction; only then approve first 0.9.x implementation build.
