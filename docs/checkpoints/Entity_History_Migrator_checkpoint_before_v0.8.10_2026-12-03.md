# Entity History Migrator — checkpoint before v0.8.10

**Date:** 2026-12-03  
**Current version:** 0.8.9 (feature branch, user-verified Select All and Ignore List)  
**Stable main:** 0.7.13  
**Next planned version:** 0.8.10 — unified architecture, Worker and logging, history protection  
**Subsequent planned version:** 0.9.0 — actual Orphanic Delete

> Starting context for a new chat. **No further build, commit, push, merge or source code change without explicit user approval.** This checkpoint is not approval to implement. Verify HEAD again and clarify open points before building. The plans described here are not completed code.

## 1. Repository and verified state

| Item | State |
|---|---|
| Repository | `Combinatix/entity-history-migrator` |
| Feature branch | `feature/orphanic-0.8.0` |
| HEAD 0.8.9 | `9e27470be0355a6517212cacce69c75433f0c69f` |
| Tree | `971dab470fa2cfbd90ba48fc8d3f0f4f1798287b` |
| Commit | `feat(orphanic): 0.8.9 select all across tree and cached record counts` |
| CI | run `47183523359`, completed / success |
| Main manifest | `0.7.13`, verified 2026-12-03 |
| HA runtime | User confirmed 0.8.8 and 0.8.9; scope below |

- Repository: https://github.com/Combinatix/entity-history-migrator
- Feature branch: https://github.com/Combinatix/entity-history-migrator/tree/feature/orphanic-0.8.0
- Commit 0.8.9: https://github.com/Combinatix/entity-history-migrator/commit/9e27470be0355a6517212cacce69c75433f0c69f
- ZIP: https://github.com/Combinatix/entity-history-migrator/archive/9e27470be0355a6517212cacce69c75433f0c69f.zip
- CI: https://github.com/Combinatix/entity-history-migrator/actions/runs/47183523359
- TESTS: https://github.com/Combinatix/entity-history-migrator/blob/9e27470be0355a6517212cacce69c75433f0c69f/TESTS.md

No release or merge to main was performed. The ZIP is the commit source archive. To install as described in README, copy `custom_components/entity_history_migrator` to `/config/custom_components/entity_history_migrator/` and restart HA. HACS metadata exists, but HACS approval has not been demonstrated.

## 2. Fundamental philosophy and rules

EHM (Entity History Migrator) is a Home Assistant custom integration for external history. It encompasses two equal functional modules:

- **Migrator** — tracks lifecycle, proves history ownership and migrates the correct data between Entity IDs.
- **Orphanic** — manages physical Entity IDs with historical data that are no longer present in HA. Its own scan, Ignore List and later deletion.

The modules have their own business logic and data. A common execution process and infrastructure do not violate their independence. Orphanic must not directly read or change Migrator Timeline, Journal or Ledger. The module name is Orphanic (older proposals used Orphanik).

Development rules:

- No build without explicit approval. Do not change main or publish a release without approval.
- Separate v0.8.10 refactoring/synchronization from the destructive feature in v0.9.0. Do not change the existing migration algorithm unless necessary and approved.
- Preserve existing `unique_id`, Entity IDs, storage keys, persisted formats and settings migration. UI names are English, communication is Czech.
- Version `manifest.json`, `const.py`, `README.md`, `CHANGELOG.md`, `TESTS.md` and relevant documentation. `strings.json` and `translations/en.json` must be byte-identical.
- Distinguish CI, isolated tests and actual HA/InfluxDB runtime tests. Do not present a partial user test as complete coverage of all workflows.
- Do not publish credentials, production logs, .storage or database exports. Destructive tests in a separate test bucket.

## 3. Current Orphanic v0.8.9 — implemented

### Scan and stored state

`OrphanicManager` in `orphanic.py` receives the already configured `HistoryBackend`. `list_physical_history()` returns an inventory of `domain.entity_id`, `record_count`, `first_seen`, `last_seen`. The InfluxDB Flux backend uses the `domain` and `entity_id` tags. Scan is read-only.

Current algorithm (still WITHOUT Migrator protection):

```text
DB physical Entity IDs
  − Entity Registry IDs (including disabled)
  − State Machine IDs (including unregistered live entities)
  = Orphanic findings
  − Ignore List
  = Active findings / Repairs issue
```

Registry and State Machine are read dynamically after the database query; no hardcoded exceptions such as `sun.sun`. Mere absence during startup or reload does not prove permanent removal. Manager holds `_records`, `_ignored`, `_last_scan`, `_last_error`, `_scan_task`, `_store_lock`. Store `.storage/entity_history_migrator.orphanic` version 1 contains `storage_identity`, `ignored`, `records`, `last_scan`; backend identity is a URL/org/bucket hash. On identity change, the old state is not used. Last successful scan results are persisted; failed scans do not overwrite them. A single aggregated Repairs issue `orphanic_detection` disappears when there are zero active findings. Both **Orphanic Scan** and **Recheck again** currently launch a background task through `request_scan()`. Repeated scans do not overlap. `async_ignore()` and `async_unignore()` change the Ignore List, not the DB; unignore requests a scan.

### Development 0.8.5–0.8.9

| Version | Changes |
|---|---|
| 0.8.5 | Recursive prefix menu, shared pure Python `entity_navigation.py`; user confirmed practical usability. |
| 0.8.6 | Same navigation in Settings, checked by default; Registry + State Machine instead of Registry alone. |
| 0.8.7 | Ignore/Remove immediately on Submit, without review/Confirm. |
| 0.8.8 | Conditional ConstantSelector warning, final native Close. User confirmed that it works very well. Commit `0b5f1cc0edab105ff345b6fd31477fff6c257b02`, CI `46320515180` PASS. |
| 0.8.9 | Select All at every group level and across all domains; all checkboxes checked; cached record counts. |

### Exact UI and navigation

Repairs and Settings → Orphanic — Ignored entities use the same navigation: domains ordered by descending entity count, then prefix groups based on complete underscore-delimited tokens. A group has at least two entities; intermediate common prefixes without a choice are skipped. A mixed level has `Individual entities (n)`. A leaf has checkboxes, no redundant Select All. Menu has `Select All (n)` before `← Back`; Repairs root before `Recheck again`, Settings root before `← Back`. Select All opens a flat list of the current scope, at root across all domains. All items are checked on entering anew, with no exception for root. Back returns exactly one visible level, in a list via Action `← Back` + Submit, without requiring selection. On validation error, an explicitly empty selection must not be reset to all checked.

Checkbox label, e.g. `sensor.old_temperature (125 430)`; value remains the exact unchanged Entity ID. `entity_options()` uses `record_counts` from the last successful scan, with `(unknown)` for missing data. Do not make additional DB queries during navigation. Count = Flux rows / stored `_field` values, not the count of distinct measurements. A single state update with multiple fields may have multiple records. The user wants this information to check the deletion scope. Count is informational, not a current guarantee.

Repairs Action: Ignore selected, Delete selected, ← Back. Ignore → Submit directly saves exactly the selected IDs. Settings Action: Remove from Ignore List, ← Back; Remove → Submit directly removes them and requests a scan. Native terminal Close, no Back in terminal dialog. Do not add further confirmation dialogs for the user. Delete currently only displays a notice that it is not implemented; **no history is deleted**.

Exact Delete warning:

`⚠️ All historical data for the selected entities will be permanently deleted.`

HA 2026.11+ conditional `data_entry_flow.Optional(... visible={"field": "action", "value": "delete"})` + ConstantSelector. Fallback for older HA: dropdown `⚠ Delete selected (destructive)`. Delete Submit now calls `async_abort(reason="delete_unavailable")`, with no history/Ignore List changes. Warning is backend-neutral. User does not want another confirmation or Cancel Delete; a separate backup recommendation is unnecessary, the existing warning is sufficient.

`EntityPrefixNavigator` maintains `_path` (prefix, mode groups/individual/all), `PrefixLevel` contains prefix, groups, individuals, individual_only, all_only, count, label. `EntityPrefixNavigator(None)` is root all-domains flat. Both flow adapters in `orphanic.py` (`OrphanicRepairFlow`) and `config_flow.py` (`EntityHistoryMigratorOptionsFlow`) have `_leaf_snapshot`, `_menu_level`, `_root_snapshot`, `_group_options`, `_selected_ids`, `_selected_domain`. They check the current scope and snapshot during selection and Submit. Do not add new IDs without display/explicit selection.

### Test status

User after deploying 0.8.9 (translated): “Everything seems to work as it should. I tried the new Select All > Ignore Selected and it worked both in the issue and in settings.” In settings, the corresponding Action is Remove from Ignore List. Record the user test in `TESTS.md` EH-045 at the next approved build; the exact scope of the test is not confirmed beyond this message. EH-044 (0.8.8) is PARTIAL — user confirmed in the repository. EH-045 is still NOT TESTED in the repository, not because the user did not test anything, but because no further commit followed the message.

CI 0.8.9 PASS: `scripts/validate.py` + `scripts/test_entity_navigation.py` (pure module and AST-extracted actual HA flow classes with lightweight stubs). Checks flatten, default selected, root and nested Back, label/value, stale snapshot and cross-domain selection, warning/fallback, Registry + State Machine, empty Ignore List. It is not an HA runtime or InfluxDB write test. Migrator write runtime was last extensively verified in v0.7.7.

## 4. Current Worker (verified in 0.8.9 code)

`engine/worker.py::async_worker()` is the only persistent Migrator background task, launched in `__init__.py` via `entry.async_create_background_task`. Inputs: hass, entry, timeline, journal, backend, trace. Lock `hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())` protects the entire Worker lifecycle across reloads too; it is NOT a per-operation lock. Orphanic does not use this Worker today.

Registry listener creates immutable Timeline lifecycle events, on rename calls `journal.async_register_rename_revision()`. Repairs decisions change the Journal revision state or enqueue a separate `DeletionRequest` (delete/keep, approved segments, storage identity). Worker periodically reads Journal and atomically claims an eligible current revision. Creation of an event does not imply immediate execution; settling delay and retry timing matter. Requests are not globally FIFO.

Priority order of the current loop:

1. `journal.async_claim_custom_target_for_write(timeline)`
2. `journal.async_claim_delete_for_write(timeline)`
3. `journal.async_claim_merge_for_write(timeline)`
4. `journal.async_claim_ready_for_write(timeline)`
5. `journal.next_deletion_request(backend.storage_identity)`
6. `journal.async_claim_next(settling_delay, timeline)` (pending/retry analysis, oldest eligible current revision)

First four only when `backend.write_enabled`. After processing usually `async_sync_conflict_issues` and `INTER_JOB_DELAY = 10 s`, then repeat from the top. If no eligible job: `WORKER_POLL_INTERVAL = 5 s`. `DEFAULT_MIGRATION_DELAY = 60 s`. Analysis itself can write Ledger metadata via `ensure_ledger` / `_async_run_write`, so it is not purely read-only. A mechanism exists to wait for an in-flight executor mutation during cancellation; it must remain safe across reloads.

Journal is persisted mutable processing state. It also contains separate `DeletionRequest` entries with queued/review/failed state. Migrator already has its own priorities, recovery and retries; Orphanic must not adopt them.

## 5. Current v0.8.10 plan — unification, WITHOUT actual Delete

**Latest agreement supersedes older proposals:** no second separate Delete Worker, no persistent Orphanic Journal, no blocking all of Orphanic because of one unresolved Migrator issue. User accepted shared Worker and RAM queue. Exact implementation not yet approved; clarify open points in §7 before building.

### 5.1 One shared EHM Worker

```text
Migrator                           Orphanic
Persistent Migrator Journal        Orphanic Queue (RAM)
          \                       /
             EHM Worker
        sequential job execution
                    |
             HistoryBackend
```

- Keep functional modules separate and the original Migrator Journal format unchanged.
- Extend existing `async_worker()` into an EHM Worker serving both request sources. Original proposal `async_migration_worker()` is no longer suitable for the shared Worker; do not rename blindly.
- Preserve existing Migrator priorities. Migrator ready jobs take precedence; Orphanic is processed when no Migrator job is currently eligible. Waiting for the user, settling delay or retry deadline does not block Orphanic globally.
- Proposed priorities 7 = Orphanic Delete (only in 0.9.0), 8 = Orphanic Scan. A logical operation already started is not interrupted. Split future bulk Delete into individual Entity IDs to reevaluate priorities between entities. Rescan only after batch completion. Exact priority/FIFO mechanism remains open (see §7).
- Orphanic request_scan should no longer launch a parallel DB scan outside Worker, but enqueue a request. All scan sources (button, Recheck again, unignore, future final rescan) should take the same path. UI must correctly distinguish queued vs scanning, retain deduplication. Ignore/Remove are local storage management only and can remain immediate.
- RAM queue, e.g. `collections.deque` (`append`, `popleft`); Python `asyncio.Queue` is not necessary for the existing polling Worker. FIFO within the same priority. No automatic recovery of Orphanic jobs after restart; persist only Ignore List and last successful inventory. After restart a new scan reveals undeleted and partially deleted data; user decides again. Automatic startup scan was not agreed.
- Caution: actual serialization only if all relevant DB operations go through the shared Worker. Review setup/reconciliation, Registry event listener, Repairs, Ledger, executor cancellation and reload. `worker_lock` is a lifetime lock; do not reacquire it inside Worker. Do not remove reload protection. An additional write lock may be unnecessary only after verifying all write paths.

### 5.2 Operation Coordinator / Protected Entity IDs

Original global blocking of Scan/Delete on any pending/failed/conflict job was explicitly reconsidered. New rule:

```text
DB physical IDs − Registry IDs − State Machine IDs
                − Migrator Protected Entity IDs
                = Orphanic eligible findings
                − Ignore List = Repairs issue
```

- Dynamically protect all actually affected IDs in unfinished Migrator requests and unresolved Migrator Repairs issues, not only `old_entity_id`/`new_entity_id`. Include physical source/target IDs, historical aliases and relevant custom archive/ledger physical locations and deletion segments if the request can use them. Exact calculation must be verified against code.
- Orphanic does not import Journal/Timeline/Ledger and must not read or change them. Migrator provides a read-only protected-set provider (possibly a shared thin `operation_coordinator.py`). This mechanism is neither its own Worker nor a second persistent database.
- Protection is dynamic, **not an Ignore List**. It disappears automatically after actual resolution of the request; other unrelated entities can be scanned and later deleted even with an unresolved issue. Do not treat mere visibility of an HA Repair issue as authoritative state (it may be hidden/ignored, a deletion issue can exist before a DeletionRequest).
- Evaluate protection freshly before publishing scan results. Before future Delete reevaluate it for each entity, together with Registry/State Machine and current selection state.
- Do not expose unresolved issues and unfinished requests to unprotected history merely because they are not ready. Superseded/historical completed requests should not indefinitely block without further reason. Assess exceptions and terminal states carefully; an ambiguous or incomplete provider must not mean “no protection” for a destructive operation.
- Clarify how to display protection when state changes between scans: retain inventory separately from the dynamic filter, or require a rescan. It is not yet decided whether protected IDs must become visible again automatically without a scan. In actual Delete, definitely do not use them based only on cache.

### 5.3 Terminology and diagnostic names

EHM is the overarching integration, Migrator and Orphanic are functional modules, Worker is the technical executor for both. Do not rename the entire `engine/` merely for cosmetics. Current proposed sensor names:

| Current | Proposal |
|---|---|
| Queued migrations | Migrator Queued migrations |
| Ready migrations | Migrator Ready migrations |
| Conflicts | Migrator Conflicts |
| Approved migrations | Migrator Approved migrations |
| Ignored migrations | Migrator Ignored migrations |
| No source data | Migrator No source data |
| Failed migrations | Migrator Failed migrations |
| Orphaned entities | Orphanic Orphaned entities |
| Orphanic ignored entities | unchanged |
| Orphanic Last scan | unchanged |
| Orphanic Scan status | unchanged |

These are display names. Do not forcibly rename existing `unique_id` or Entity IDs. `Migrator status` does not currently exist; a new sensor was not approved as part of refactoring. Address shared Worker status separately if needed. Retain Settings → Migrator settings. Unify dialog and documentation wording so “Worker” means not exclusively Migrator, but an internal EHM process. Do not change semantics of existing states without a decision.

### 5.4 Shared TraceLog

Agreed: one file `/config/entity_history_migrator.log`, one shared logger instance with `asyncio.Lock`, move the class from `engine/worker.py` into shared `trace_log.py` (proposal). Prefixes `[Migrator]`, `[Orphanic]`, possibly `[EHM]` for shared start/stop (last is a proposal, not a user decision). Retain UTC ISO timestamps, rotation, existing `Enable logging in /config/entity_history_migrator.log` option. HA debug logging is independent of disk trace option. Important errors and Delete results also in standard HA log regardless of TraceLog option. Log scan start/end/failure, Ignore/Remove, enqueue and future Delete. Handle log write failure so it does not interrupt a safety check or final scan; do not let logging silently change a DB operation result.

### 5.5 Tests in v0.8.10

- Record v0.8.9 runtime confirmation, new naming tests, preservation of `unique_id`, storage and existing workflows.
- One Worker, both job sources, original Migrator priorities and claim/retry; FIFO Orphanic, scan deduplication, queued/scanning, requests from button/Repair/unignore, no RAM queue recovery after restart.
- Non-overlapping database operations including reload/cancellation, audit paths outside Worker. New ready Migrator job between Orphanic jobs.
- Protected IDs for pending/retry/failed/conflict/approval/deletion issue, superseded and historical revisions, physical segments/aliases, changes during scan; unrelated orphans are not globally blocked. Provider failure does not lead to unprotected deletion.
- Log prefixes and shared instance, log enabled/disabled, rotation, errors. Navigation/Ignore/Remove regression tests. Still no Orphanic DB delete.

## 6. v0.9.0 plan — actual Orphanic Delete (proposal only)

### Backend

`HistoryBackend` already has `capabilities.supports_delete`, `write_enabled`, `storage_identity`, `count_all_history(entity_id)`, `history_time_bounds(entity_id)`, `delete_records(entity_id, start, stop)`, `count_records`, `count_measurements`, `list_physical_history()`. Proposed new method `delete_all_history(entity_id)` with exact backend scope. Orphanic must not construct Flux predicates or derive time boundaries. Current Flux backend returns True for `write_enabled`; this is not proof of token write permission. Before implementation verify delete API, time boundaries (start/stop, nanoseconds, future-dated records), matching scope of scan/count/delete/verify, explicit predicate and server/org/bucket identity.

### Process from Submit to final rescan

1. User selects exact Entity IDs, sees cached counts, chooses Delete selected (existing warning) and Submit. **No further Confirm, no Cancel Delete.** Delete all is not a separate action — Select All provides a list of checked IDs.
2. Immutable snapshot of explicitly selected IDs, validate current scope/snapshot, backend supports_delete, write_enabled and storage_identity; reject a second active/queued Delete batch. Enqueue RAM job; terminal native Close dialog states that it was queued, not that data has already been deleted.
3. Shared EHM Worker processes one entity at a time according to priorities; determine current count before each. NO_HISTORY if empty. Verify current backend, ID still eligible and not ignored, Registry and State Machine, Protected IDs. Check as close to DELETE command as possible; this is not an absolute guarantee against HA changes or external writes during the DB request. Do not read only a stale scan.
4. Exact `delete_all_history(entity_id)` for one entity. Mandatory validation of full `domain.entity_id` and nonempty exact predicate; no wildcards, prefix delete, empty predicate, bucket deletion or universal Select All command. Verify storage identity on repeated claim too. In Flux backend exact match of `domain` AND `entity_id` tags with safe escaping; existing `_delete_predicate` requires audit before the new destructive path.
5. `count_all_history()` after DELETE; success only if 0 records remain. Error or remaining data means FAILED; do not conceal an ambiguous/partial result. Do not promise an exact number of deleted records if DB cannot reliably demonstrate it; pre/post count can be approximate with concurrent external writes.
6. Log outcome, update progress, reevaluate priorities for next entity. Local failure → continue, systemic failure (connection, permission, backend identity, etc.) → stop batch and mark remaining NOT_PROCESSED. No automatic retry. On restart/reload, do not resume deletion from RAM; safely await any in-flight executor write if lifecycle permits and do not admit a new Worker before completion. Not guaranteed on a hard HA crash.
7. After normal completion or partial failure, launch a full rescan through shared Worker (while integration is running). After restart, a new scan is needed before the next operation; automatic startup scan is still undecided. Successful rescan updates cached findings/Repairs, zero active findings closes issue, failure retains last successful scan. Do not remove findings solely based on DELETE response. If scan fails, clearly report that results are stale.

### Outcomes and diagnostics

`DELETED` (verified zero), `NO_HISTORY` (already empty), `SKIPPED` (entity exists/protected/otherwise ineligible), `FAILED` (delete or verification failure), `NOT_PROCESSED` (batch stopped). Summary with counts of all outcomes, reason, entity ID, pre/post counts, time, job ID, rescan status. Log individual failures and summary to TraceLog/HA log. This is not a durable deletion journal or automatic retry.

Proposed sensors `Orphanic Delete status` and `Orphanic Delete progress` (processed/total entity count, %; summary attributes). Exact states, metadata and summary persistence remain to be decided. Do not introduce Cancel Delete or another confirmation dialog.

### Actual deletion testing

Integration test in an isolated bucket: exactly one entity including multiple fields/measurements/tags, similar prefixes and different domain, target bucket identity, Select All across multiple domains, disallowed/malformed/empty ID, stale selection, newly created or disabled entity, State Machine only, Migrator protection, permission/network failure, partial delete and verification failure, reload/interruption, successful and failed rescan. Verify that unaffected entities, other bucket and internal Ledger metadata are unchanged. Do not perform the first destructive test on production DB.

## 7. Open questions before implementation

1. **Protected IDs — hardest part:** define authoritative active revision/deletion issue states; include unresolved deletion Repairs before a decision and actual physical aliases/segments, not only rename ID pairs. Review older storage identity audit, startup event races. Decide behavior when user chooses Ignore/Keep (terminal decision need not imply consent to later orphan delete; test, do not automate without agreement). Protect unfinished requests even when an issue is hidden.
2. **Shared Worker:** preserve original priorities without breaking Migrator. Choose detailed interface between Worker and both modules, FIFO Orphanic versus Delete priority, cadence between Orphanic jobs, deduplication/final rescan. Last discussion accepted RAM deque, not detailed scheduling code. Review Orphanic starvation and non-overlap of DB writes from other paths.
3. **Count change between scan and Delete:** undecided whether to skip if records increase or delete the entire still-eligible ID. Do not equate cached count with consent to newly created history.
4. **Restart/reload and freshness:** do not automatically continue unfinished Delete (agreed); exact shutdown behavior and need for a fresh scan before next Delete still to be worked out. Final rescan cannot be guaranteed on an HA crash.
5. **Status UI:** queued/scanning state, future Delete states and progress, possible shared Worker status. Scope of new sensors and automatic display of protected finding changes without scan not decided.
6. **Module independence:** do not globally block Orphanic during pending Migrator work; older proposal superseded by protected-set model. Shared execution is not shared business logic.

## 8. Source orientation and build workflow

```text
custom_components/entity_history_migrator/
  __init__.py                   setup, lifecycle listener, reconciliation
  const.py, manifest.json      version, constants
  config_flow.py               config + options / Ignored entities
  repairs.py                   Migrator Repairs + Orphanic routing
  orphanic.py                  manager, scan, Ignore List, Repairs flow
  entity_navigation.py         pure navigation + entity_options
  button.py, sensor.py         Orphanic Scan, diagnostic sensors
  diagnostics.py, helpers.py
  engine/
    worker.py                  current Worker + TraceLog
    journal.py, timeline.py, ownership.py, ledger.py
  backends/
    base.py, influxdb_flux.py, __init__.py
  strings.json, translations/en.json
  # Proposed for 0.8.10: trace_log.py, thin provider/coordinator if needed
scripts/validate.py
scripts/test_entity_navigation.py
.github/workflows/validate.yml
README.md, CHANGELOG.md, TESTS.md, CONTRIBUTING.md
docs/ORPHANIC_RECHECK.md       current Orphanic design (*)
docs/ORPHANIK_RECHECK.md       old proposal, not current spec (*)
```

(*) Documentation note (2026-12-05): the standalone Orphanic specifications have been superseded and consolidated into [DEVELOPER_GUIDE.md — Orphanic](../DEVELOPER_GUIDE.md#orphanic). Original names and historical descriptions are retained above; the old files are available in Git history.

After explicit approval: fetch branch HEAD/tree and exact source files; create atomic Git tree/commit with parent HEAD; update feature ref with expected SHA, no force; check GitHub Actions for exact commit. No main modifications. Validate using `python scripts/validate.py` (CI Python 3.12). Keep user informed of actual CI result, link ZIP and commit. If CI not yet complete do not claim PASS. Existing AST tests use stub Manager/Flow/selectors, will require adaptation for new coordinator/queue; add focused pure tests rather than deleting coverage. Update docs to reflect newest architecture, replacing outdated standalone-worker and global-blocking plans.

GitHub tools (connected at checkpoint creation): `mcp__GitHub__fetch`, `fetch_file`, `create_tree`, `create_commit`, `update_ref` via functions.exec. For head `https://api.github.com/repos/Combinatix/entity-history-migrator/branches/feature/orphanic-0.8.0`. For CI `/actions/runs?head_sha=<commit>`.

## 9. Historical context and limitations

The following appendix carries forward relevant earlier history from checkpoint 0.8.4. Migrator architecture and historical tests remain valuable but are not a new audit of 0.8.9. All newer Orphanic decisions in §3–7 above take precedence over older proposals. Complete historical chat transcripts were not available again; previous summary and current conversation were used together with directly verified repository sources. User has not yet requested build 0.8.10.

## Appendix A — Migrator architecture (historical checkpoint 0.8.4)

### A.1 Engine and database Backends

Database-independent logic resides in `engine/`. Database access is through `backends/base.py` (`HistoryBackend`); current implementation is `backends/influxdb_flux.py`. Integration uses existing HA InfluxDB v2 configuration, does not require token reentry. Expects exactly one active InfluxDB v2 connection; with zero or ambiguous connections, config flow aborts.

Backend interface includes `storage_identity`, `target_name`, `write_enabled`, connection verification, record and measurement counts, units, history time bounds, `copy_records`, `delete_records`, `list_ledger_entries`, `append_ledger_entry` and newly `list_physical_history`.

Dependency: `influxdb-client==1.50.0`. Test register records InfluxDB OSS 2.9.1. Current connection and production credentials do not belong in the checkpoint.

### A.2 Timeline — immutable lifecycle events

`engine/timeline.py` — append-only record of facts by stable `registry_entry_id`, not merely entity name. HA Entity Registry is authoritative source of current state. Timeline preserves the past that can no longer be reconstructed from current Registry.

Events: `rename`, `delete`, `restore`; contain their own `id`, `registry_entry_id`, `event_timestamp`, `entity_id`, optionally `previous_entity_id` and `ownership_start`. Older rename records are normalized, legacy keys retained for inspection.

Original alias store was abandoned because `known_alias=True` does not prove ownership of all data stored under an alias. Same physical ID can be used by different entities at different times.

### A.3 Ownership intervals

`engine/ownership.py` derives half-open intervals `[start, stop)`; active interval has `stop=None`. Rename closes old interval and opens new one. Delete closes interval, Restore of same stable Registry ID opens new one. The gap between Delete and Restore is not owned history. Discontinuous timeline raises `OwnershipTimelineError`.

Baseline in current code: first rename without `ownership_start` starts at EPOCH `1970-01-01T00:00:00.000000Z` with `baseline=True`. If explicit start is known, use it. First delete has `baseline=False`; takes explicit start or EPOCH. This describes implementation, not a claim that EPOCH alone proves actual ownership of old records. Closed intervals are relevant for database operations.

### A.4 Journal — mutable processing state

`engine/journal.py` records processing of specific immutable Timeline revisions. Contains state, attempts, errors, decisions and recovery mechanism. Newer revision can supersede an older one. Deletion Requests are separate persistent decisions tied to deletion event and storage identity.

Typical states: pending, analyzing, retry, ready, migrating, completed, conflict, no_source, failed, superseded, approved_merge, approved_delete, approved_custom_target, ignored.

### A.5 Ledger — actual physical history location

`engine/ledger.py` works with append-only database ledger records. A logical ownership interval may not be stored under its original Entity ID after an earlier migration. Ledger tracks the latest physical location of a segment. Deterministic record identifiers permit idempotent retry. Archive is recorded separately; unknown archived history does not automatically become proven history of the entity.

Deletion flow stores intent before processing segments and completion only after completion; a remaining request can safely be reevaluated. A changed approved plan requires a new review.

### A.6 Worker, write workflows and Repairs

`engine/worker.py` performs analysis and subsequent write workflows. Known safety principle: COPY → verify copy → DELETE corresponding source interval → verify deletion. Do not remove original data before the copy is proven. Default settling delay after rename 60 s, range 0–3600 s.

- **Ready:** proven history without unresolved conflict.
- **Merge:** retain existing unknown target history and combine with migrated history, only for compatible units/physical quantities.
- **Delete:** remove conflicting target history, then migrate proven source history; destructive, requires confirmation.
- **Rename historical data / custom target:** archive unknown target history under an unused ID of the same domain, verify archive, then continue migration. Archive ID must not collide with existing entity, reserved alias or existing history.
- **Ignore:** both histories remain unchanged; unknown history does not become proven ownership. A later rename may move only proven segments.
- **Deleted entity history:** optional separate Repair — Delete historical data or Keep historical data, only for proven intervals. Unknown and archived records outside scope remain untouched.

UI terminology: Old Entity ID, New Entity ID, Old Entity History, New Entity History, Archive Entity ID, Archive Entity History, Deleted Entity ID. Measurements and backend records are not the same; report e.g. `181 measurements (1,234 records) · A`. `No unit` only if a unit is actually unset, otherwise `Not identified` for unidentified quantity/metadata.

Repairs timestamps since 0.7.13: local HA timezone, `YYYY-MM-DD HH:MM:SS TZ`, no fractional seconds. Internal timestamps remain UTC. Trace logging: `/config/entity_history_migrator.log`, configurable; limit in `const.py` 2 MiB.

## Appendix B — Migrator development and historical tests

Detailed primary register: [`TESTS.md`](https://github.com/Combinatix/entity-history-migrator/blob/8cee076c3cdf62298419315b032d834bc8fe63ba/TESTS.md). The following is a selection of important milestones, not a new audit of all source files.

| Version | Result / change |
|---|---|
| 0.3.4–0.3.6 | Alias store experiments; `known_alias=True` insufficient. Proposed move to append-only rename timeline in 0.4.0. |
| 0.6.x | Engine/Backends separation; checkpoint historically recorded Ready/Merge recovery after COPY before DELETE. |
| 0.6.4 | According to older chat, measurement counting fixed; double rename through an alias without its own physical history passed. |
| 0.7.0 | UI/debug and documentation cleanup; Timeline/Journal/Ledger logic preserved. |
| 0.7.2 | EH-001/002 PASS: ordinary rename 4 410 records / 735 measurements; rename-back two windows, total 4 962 records / 827 measurements. |
| 0.7.3 | EH-003/004/005 PASS: rename/delete/restore, gap preservation, selected startup reconciliation scenarios. Five intervals, 1 662 migrated records in one Ready window. |
| 0.7.4 | Confirmation experiment deferred; according to register not deployed. |
| 0.7.5–0.7.6 | Deletion decisions recorded; worker regression: `TypeError: delete_deletion_history() takes 3 positional arguments but 6 were given`; at least 11 retries. |
| 0.7.7 | Regression fixed, pending rename continued on attempt 12. Main runtime-verified engine baseline. |
| 0.7.8–0.7.9 | Repairs and time boundary changes; 0.7.9 failed to render literal `\n` correctly. |
| 0.7.10–0.7.12 | Wording cleanup, terminology, shorter confirmation, Back from custom archive, remove redundant blocks. Some screens user-confirmed, not all runtime flows tested. |
| 0.7.13 | Consistent HA local time formatting; stable deployed baseline according to previous conversation, not fully runtime-tested for all operations. |

### Significant 0.7.7 tests

- EH-009/010: `sensor.test_voltage`, 33 885 proven source records and 460 828 unknown target records, compatible V. Merge reached 494 713 target records; source interval verified empty.
- EH-011: multiple ownership windows, 1 965 unknown target records preserved; final target 500 738 records.
- EH-012: removed 2 350 unknown target records, migrated proven source, final target 500 828 records.
- EH-013: archive of 41 380 unknown records verified, subsequent migration; target 500 898 records.
- EH-014: rename to archive alias detected unknown conflict; rename back migrated 501 008 proven records in six Ready windows.
- EH-015: Ignore and subsequent rename — user confirmed unknown history remained untouched.
- EH-021: Current (A) versus Voltage (V) — Merge was not offered, rename-back preserved conflicting history. User confirmed.
- EH-022 **FAIL:** A → B → A while integration is disabled cannot be detected retrospectively from the final ID.
- EH-023 **FAIL:** deletion while integration was disabled was not reconciled in the particular test. Registry entry without previous Timeline may be skipped; exact state of tested Timeline was not confirmed.

### Open Migrator audit findings

The 0.7.7 audit of 2026-11-08 identified three areas:

1. Storage identity: rename Journal was not firmly bound to a specific InfluxDB server/org/bucket, whereas Deletion Requests had this protection. The status of the rename workflow fix was not fully reaudited in the new checkpoint either; do not automatically assume it is complete.
2. Startup reconciliation: current Registry cannot reconstruct all intermediate events while integration was disabled; substitute time boundary is a limitation and must not be presented as an exact lifecycle fact.
3. Orphan detector needed independent inventory of physical Entity IDs, time bounds and counts. This third point is now implemented in Orphanic preview; detailed runtime verification remains.

EH-024 to EH-035 in the test register cover unverified UI/confirmation scenarios, local timezone, removal of an ESPHome sensor and Orphanic Ignore/persistence/failure retention. Do not confuse Registry deletion with `unavailable` state.


## Conclusion

**Baseline: 0.8.9, CI PASS, user confirmed Select All/Ignore in Repairs and management in Settings. Plan 0.8.10: shared EHM Worker, Orphanic Queue in RAM, dynamic protection of specific Migrator IDs, unified terminology and TraceLog. Actual Delete only in v0.9.0. No new build or repository change when creating this file.**
