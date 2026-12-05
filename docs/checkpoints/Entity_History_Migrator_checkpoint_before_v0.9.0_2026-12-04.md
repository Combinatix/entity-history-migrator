# Entity History Migrator — checkpoint before v0.9.0

**Date:** 2026-12-04  
**Baseline build:** 0.8.18 (final stabilization build of the 0.8.x series, user-verified)  
**Stable main:** 0.7.13  
**Next milestones:** 0.9.x — Orphanic Deletion; 1.0.0 — first stable public release; 2.0.0 — Reference Inspector.

> Starting document for the next chat and development. Supersedes the planning sections of the checkpoint before 0.8.10; the old document remains a historical record. No new build, code change, commit, push, merge or release without explicit user approval. Saving this checkpoint is not approval to implement 0.9.0. Verify HEAD and approve the specific scope before the next build.

## 1. Verified repository baseline

| Item | Value |
|---|---|
| Repository | `Combinatix/entity-history-migrator` |
| Feature branch | `feature/orphanic-0.8.0` |
| Latest 0.8.18 source commit | `e90ef856864a67016b0f51d89583c319cff709e9` |
| Source build tree | `c18af9e4af5c4007328bde0eb5ea23eb63142a09` |
| CI 0.8.18 | `47330081970`: validate PASS, native-ha-compatibility PASS |
| Main manifest | 0.7.13, reverified 2026-12-04 |
| HA runtime | User confirmed 0.8.17 and working Settings in 0.8.18; details below |

- [0.8.18 source commit](https://github.com/Combinatix/entity-history-migrator/commit/e90ef856864a67016b0f51d89583c319cff709e9)
- [ZIP 0.8.18](https://github.com/Combinatix/entity-history-migrator/archive/e90ef856864a67016b0f51d89583c319cff709e9.zip)
- [CI 0.8.18](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970)
- [CI 0.8.17](https://github.com/Combinatix/entity-history-migrator/actions/runs/47326421842)
- [Test Register](../../TESTS.md)
- [Changelog](../../CHANGELOG.md)
- [Previous checkpoint](Entity_History_Migrator_checkpoint_before_v0.8.10_2026-12-03.md)

The commit saving this document is a documentation-only addition to the exact source commit stated above. It changes neither the version, source code nor persistent data. No merge, tag or release was performed.

## 2. Philosophy, modules and responsibility boundaries

Entity History Migrator (EHM) is the overarching Home Assistant custom integration. Each functional module has its own business logic, diagnostics and Repairs, but shared technical infrastructure.

- **Migrator:** history continuity through Entity ID changes, proving ownership using Timeline, Journal and Ledger, resolving conflicts, deletion and restoration.
- **Orphanic:** inventory of physical Entity IDs no longer present in HA; its own Ignore List, scan, Repairs and, in 0.9.x, approved deletion of the entire history of selected orphan IDs.
- **Reference Inspector:** planned third module and Device for 2.0.0; checks Entity ID references in HA configuration. Not part of 0.9.x or a prerequisite for 1.0.0.

Rules:
- Do not change existing Migrator behavior without explicit approval. Refactoring must preserve the meaning of states, priorities, ownership and time boundaries.
- Modules must not directly access one another's internal data structures. Orphanic receives a read-only scan gate, not Journal/Timeline/Ledger. Future Inspector may use an explicit read-only interface to lifecycle facts.
- Preserve existing unique IDs, devices, storage keys, formats and configuration. Do not change main before the agreed public release.
- Native HA UI, English names and dialogs; no custom frontend. Communication in Czech.
- Do not create folders or abstractions without a real reason. Shared code in the root module, thematic directories for multiple genuinely related files.
- Version manifest/const/documentation for approved builds. `strings.json` and `translations/en.json` must remain identical.
- Record CI, isolated tests and actual HA/InfluxDB runtime tests separately. Do not publish private logs, .storage, tokens or production data exports.

## 3. Architecture 0.8.18 — implemented

```text
custom_components/entity_history_migrator/
    __init__.py                setup/unload, lifecycle, reconciliation
    migrator/
        __init__.py
        timeline.py            immutable lifecycle facts
        journal.py             persistent processing/approval state
        ledger.py              DB ownership and deletion audit
        ownership.py           ownership analysis
        status.py              diagnostic counts and scan gate
        repairs.py             Migrator repair flows
    orphanic/
        __init__.py
        manager.py             scan, RAM inventory, Ignore List
        repairs.py             Orphanic repair flow
    backends/
        __init__.py            backend creation/connection description
        base.py                backend contract
        influxdb_flux.py       all Flux and InfluxDB-specific operations
    entity_navigation.py       shared prefix navigation and selection flow
    trace.py                   shared TraceLog
    worker.py                  Migrator Worker today; shared in 0.9.x
    config_flow.py             setup and options / Ignored entities
    repairs.py                 HA-required repair dispatch only
    helpers.py                 shared formatting and unit utilities
    sensor.py, button.py, binary_sensor.py
    diagnostics.py, const.py, manifest.json
    brand/, strings.json, translations/
scripts/
    validate.py
    test_entity_navigation.py
    test_refactoring.py
    test_restoration.py
.github/workflows/validate.yml
```

Two HA Devices: **Migrator** (config entry ID identifier) and **Orphanic** (config entry ID + `_orphanic`). Eleven entities in total, without changes to existing unique IDs.

| Device | Entity / purpose |
|---|---|
| Migrator | Queued, Completed, Skipped, Failed |
| Orphanic | Orphaned entities, Ignored entities, Last scan, Scan status |
| Orphanic | Scan, Clear Scan (buttons); Blocked by Migrator (binary sensor + reason) |

Queued = current unfinished rename revisions (pending/analyzing/retry/ready/migrating/approved*); Completed and Skipped = counts of retained terminal revisions, Skipped = ignored + no_source; Failed = current failed revisions. These are not counts of time windows or deletion requests. Diagnostic sensors use existing 5s polling. English description attributes are excluded from HA Recorder; dynamic reason remains.

### Persistence and backend

- `.storage/entity_history_migrator.timeline` v1: rename/delete/restore by stable Registry ID.
- `.storage/entity_history_migrator.journal` v1, schema `timeline-processing-v1`: rename revisions and separate deletion requests.
- InfluxDB Ledger `_entity_history_migrator_meta`: segment ownership, archive and deletion audit.
- `.storage/entity_history_migrator.orphanic` v1: storage identity + Ignore List. Inventory and Last scan are RAM-only since 0.8.15; old stored scan data are removed on load. No automatic scan after restart; orphan count / Last scan are unknown.
- Storage identity ties data to URL/org/bucket; existing approved requests cannot be redirected to another database.
- Current backend InfluxDB v2, Flux, `influxdb-client==1.50.0`, inherits connection from HA InfluxDB integration. Token is neither displayed nor duplicated in Settings.
- One TraceLog, `/config/entity_history_migrator.log`, 2 MiB rotation, prefixes [EHM], [Migrator], [Orphanic]. Logging option is shared; standard HA log is independent of file trace.

### Migrator and Entity Restoration

Registry listener records lifecycle facts; provable missing transitions are reconciled on startup. History migration uses interval ownership, not mere name equality. When ownership cannot be proven, a conflict arises and the user decides. Unchanged Merge/Delete/Ignore/Rename historical data (archive) conflict logic.

0.8.17 added Entity Restoration. Restore is provable only by the same stable Registry ID and a specific paired Delete–Restore event (even if Rename or another Delete followed).

| Original Entity Deletion state on restore | Result |
|---|---|
| Awaiting decision | Automatically close Repair, no history deletion |
| Approved, waiting | Respect approved decision |
| In progress | Allow completion |
| Completed | No change to completed decision |
| Review/failed | Retain for resolution |

Check on live restore, delayed issue creation and startup. Timeline is durable proof, Journal protects admitted approvals (including a concurrent save), Ledger protects older or interrupted approved decisions. A stale open dialog must not approve a new deletion after restore. If Ledger cannot be verified, safely retain Repair. Do not erase evidence or store a false user Keep. Any approved deletion concerns only owned history before Delete, not data created after restore; the absence interval is not appropriated. Physically deleted data cannot be recovered.

### Orphanic and scan gate

```text
Physical history inventory (backend)
    − Entity Registry IDs (including disabled)
    − live State Machine IDs
    − Ignore List
    = active findings
```

Scan is a separate read-only background task through request_scan(), **not a Worker job**. Manual Scan, Recheck again, removal from Ignore List. No periodic or startup scan. Only one scan at a time. Backend returns record_count/first_seen/last_seen; counts are field records, not distinct state updates. Scan cache serves navigation, not future deletion authority.

**Current approved protection: global blocking of Orphanic by Migrator.** Replaces older Protected Entity IDs proposals and incorporation of scans into Worker. Gate is a shared read-only function for Scan and binary sensor; blocks during lifecycle change processing, unfinished/conflict/failed current migration, open Migrator Repair and queued/review/failed deletion request for the relevant storage. Check before/after query. Orphanic issues themselves must not block Migrator. No per-ID Protected Entity IDs for 0.9.x without a new agreement.

Clear Scan clears cache, last scan/error/blocked state and aggregated Repair, not Ignore List. Automatic invalidation on Registry create/remove/actual rename, not ordinary metadata changes. Generation token + state lock prevent publication of an old scan after clear. An already running query can physically finish, but its stale result is not used. A failed scan retains previous valid cache unless invalidated in the meantime. Ignore/unignore rolls back on persistence failure; clear selected removes only selected cache records, without changing last scan or DB.

Single aggregated Repair `orphanic_detection`. Root domains by count; groups by underscore tokens, skipping redundant levels. Select All at root and groups opens a flat checked leaf. Back by one visible level, even without checked items. Stale snapshot validation, no invisible newly added IDs. Since 0.8.17 shared EntitySelectionFlow (navigation, snapshots, selection validation) for Repairs and Ignore List; specific actions and form schema remain in the corresponding flow.

Actions in Repairs: Clear selected until next scan (default), Add to Ignore List, Delete history of selected entities from DB, ← Back. Ignore List: Remove from Ignore List, ← Back. Reversible actions on Submit without further confirmation. Delete has a conditional destructive warning on HA 2026.11+ (fallback dropdown warning); in 0.8.18 still informational Close only — **Orphanic cannot delete history**.

Settings: General contains inherited connection info in a native read-only multiline text field, in order database type/URL/organization/bucket/Verify SSL, then logging checkbox. Migrator settings contains settling delay and Create a Repair issue when an entity is deleted. Connection info is not saved in options. Native HA Repair subtitle derives from integration name and is unchanged. Initial titles: Migrator — Resolve history conflict; Migrator — Resolve deleted entity history; Orphanic — Resolve orphaned entity history.

### Current Worker

One persistent Migrator background task with lifetime lock across reloads. On cancellation waits for in-flight executor write. Existing priority order:
1. approved custom target
2. approved conflict delete
3. approved merge
4. ready migration write
5. queued entity deletion decision
6. pending/retry analysis (eligible after settling delay/retry deadline)

First four with write_enabled. INTER_JOB_DELAY = 10 s; WORKER_POLL_INTERVAL = 5 s; DEFAULT_MIGRATION_DELAY = 60 s. Analysis may write Ledger metadata. Not all DB access is in Worker: setup and registry deletion may write ownership metadata; Repair flows read counts/plans and may prepare Ledger. Distinguish history mutation, metadata write and read-only query; do not move existing paths without approval. Orphanic does not use Worker in 0.8.18.

## 4. Change history 0.8.10–0.8.18

| Version | Completed scope |
|---|---|
| 0.8.10 | Shared TraceLog, module terminology |
| 0.8.11 | Separate HA Devices, unified Settings |
| 0.8.12 | Four Migrator counts, global gate, Clear selected |
| 0.8.13 | Scan feedback, entity descriptions, concise dialogs |
| 0.8.14 | Clear Scan and automatic invalidation on lifecycle change |
| 0.8.15 | RAM inventory, only Ignore List persistent, Scope wildcard labels |
| 0.8.16 | Modular directories, shared helpers, native HA utilities, CI with actual HA imports |
| 0.8.17 | Entity Restoration, shared navigation, Repair headers |
| 0.8.18 | Compact General, read-only multiline connection display |

## 5. Test results and limitations

- CI 0.8.18: validate and native-ha-compatibility SUCCESS; native job uses HA 2026.11.0 / Python 3.14 and pinned backend dependencies. Static validation and AST-based isolated regression tests use Python 3.12. This is not a real InfluxDB write test.
- CI 0.8.17: both jobs SUCCESS. After deployment, user confirmed the old Deletion Repair disappeared after Core restart. Also confirmed live restore (Repair disappears) and automatic scan result invalidation on lifecycle changes. When asked to test unified navigation and Ignore List, user stated “Everything OK” (translated), only requesting a more compact General.
- 0.8.18 user (translated): “Done, it works. It looks like a locked text field.” Working General display confirmed.
- Do not generalize these reports into exhaustive manual testing of all approval races, failed recovery and destructive operations. Tests of approved deletion during restore, exact boundaries and partial failures in live DB need separate evidence. Orphanic Deletion does not yet exist.

Known gaps:
- Failed Migrator revision can permanently block scan; recovery UX/policy undecided. Do not bypass gate.
- Ledger metadata writes outside Worker and lifecycle/reload races must be considered in destructive-operation design. Backend has no atomic transaction with HA registry; checks reduce risk but do not promise absolute protection from external writing or changes during DELETE.
- No complete pytest/HA integration suite or evidence of HACS approval. Stable public release not yet published.
- Deferred: event-driven diagnostics instead of 5s polling, scheduled/automatic scans, per-ID protection, failed-operation recovery UX, detailed coordination of additional modules.

## 6. Roadmap — approved direction

| Version | Milestone |
|---|---|
| 0.8.18 | Completed functional baseline of Migrator and read-only Orphanic |
| 0.9.x | Actual Orphanic Deletion, shared Worker, safety and testing |
| 1.0.0 | First stable public release after completing and verifying Deletion |
| 1.x | Fixes, optimizations and minor improvements |
| 2.0.0 | Reference Inspector as third module/Device |

### 6.1 0.9.x — implementation proposal, NOT YET IMPLEMENTED

Preserve existing Migrator priorities. Worker will be the technical executor of both modules' history operations, not a generic executor of every database read or all future EHM functions. Orphanic scan remains outside Worker. Shared Worker processes Orphanic Deletion only when Migrator does not block; check gate on admission and immediately before destructive operation. On new Migrator work, do not start another orphan delete. Safely complete/verify an already-started logical DB operation; do not interrupt executor write.

Previous Orphanic RAM queue plan is the starting proposal (without durable replay after restart). Separate module holds explicit user-approved ID list and backend identity; do not rewrite Migrator Journal. Exact job interface, states, pausing batch when blocked, audit persistence and recovery still require approval. Do not automatically restart a partially completed destructive batch.

Recommended sequence for 0.9.x (approve specific build numbers and changes beforehand):

1. **Backend contract design and safety audit:** backend-neutral exact whole-history deletion for one ID, review Flux predicate, start/stop, future timestamps, count/delete scope, capabilities and permissions. Preserve ownership metadata and unaffected entities. No wildcard, prefix delete, empty predicate or bucket delete. Orphanic must not construct Flux.
2. **Shared Worker and admission:** explicit snapshot of checked IDs, verified storage identity, stale selection and gate, only one queued/active Orphanic batch. Use existing warning before Submit without another Confirm/Cancel Delete (earlier agreement). Terminal UI says queued, not completed. Original Migrator order and behavior unchanged. No destructive action until safety design is approved.
3. **Per-entity deletion:** before each ID reassess actual physical state, Registry including disabled, State Machine, Ignore List, storage identity, backend capability/write and Migrator gate. A current actual ID must not be classified as orphan merely from stale cache. Exact delete and subsequent count verify zero. Reevaluate Migrator priority between entities. Do not promise transactional atomicity with HA registry.
4. **Results, progress and rescan:** individual outcomes and summary, shared TraceLog and HA log for errors. Preliminary outcomes DELETED (verified zero), NO_HISTORY, SKIPPED, FAILED, NOT_PROCESSED; continue on entity-specific error, safely stop on systemic failure; no automatic retry of destructive action. After batch completion or partial failure, request final full scan through the same independent read-only path as today; if gate blocks, do not bypass gate to scan (work out deferred/rescan feedback details). Repair is based on valid scan result, not mere delete response. Reload/hard crash may prevent rescan; new explicit scan before next deletion.
5. **Regressions and release hardening:** automated tests, native HA integration compatibility, disposable test bucket and demonstrated runtime. Only then public release.

Open questions before first destructive build:
- Exact contract of `delete_all_history(entity_id)` and its safe scope. Verify count covers the same data as DELETE and subsequent verify.
- Exact batch behavior on new Migrator blocking and cache invalidation: pause or mark remaining NOT_PROCESSED; no unsafe automatic resume. Separate approved snapshot from RAM scan results.
- What to do when record count changes after approval, especially when records are added. Cached count is informational only; consent-scope policy not yet approved.
- Whether and how to retain batch results, exact Delete status / progress diagnostics and queued/running/blocked/failed semantics. Earlier proposal was RAM queue, not a new persistent Journal; any change only explicitly.
- Serialization of history writes and metadata writes outside Worker; revalidate as close to DELETE as possible; safe shutdown/reload and classification of systemic/local errors. Do not change Migrator algorithm solely for Orphanic.
- Terminal Migrator Keep/Ignore versus later explicit Orphanic Delete: do not automatically assume new deletion permission; clarify expected semantics before release.

### 6.2 Safety and test criteria 0.9.x → 1.0.0

- Test only in a separate disposable bucket for initial destructive operations. Verify exact entity ID, similar prefixes, same object ID in another domain, multiple fields/measurements/tags, empty/malformed ID, internal Ledger and other bucket unchanged.
- Recheck before each Delete: restored/newly created entity, disabled Registry entry, State Machine-only ID, new migration, unresolved Repair, backend change, Ignore List and stale selection. Orphanic must never precede blocking Migrator work.
- Verify explicit Select All with deselection, no second batch, changed counts, no data, local/systemic failure, permission/network failure, partial delete, verify nonzero, reload/cancellation, crash recovery without auto-replay.
- Verify final rescan after success/partial failure and when blocked or failed; do not present stale findings as verified. Log and progress must accurately distinguish queued, running and actual outcome.
- Regression of all Migrator flows and Restoration (especially explicitly approved deletion, rename after restore, data after restore), Ignore List, cache invalidation, gate, entity/device identities and storage compatibility.
- Before 1.0.0 complete README, install/upgrade/safety, supported HA versions, test register and known limitations; audit secrets, dependencies, licenses and packaging/HACS metadata. Do not claim HACS publication complete without actual verification. Release/merge/tag only after explicit user approval. Request for a public release is not approval to create it now.

## 7. Future feature 2.0.0 — Reference Inspector

Goal: when Entity ID changes, determine whether automations or other configuration references broke and help repair them. Third independent Device alongside Migrator and Orphanic, own diagnostics, Repairs and options. Share lifecycle facts (stable Registry ID and alias history), TraceLog and suitable shared utilities through a clear interface. Do not proactively introduce a third Device or its infrastructure in 0.9.x.

Preliminary scope, not promised full support for all sources: Automations, Scripts, Scenes, Helpers, Dashboards and statically identifiable Jinja references. Distinguish actually invalid reference from disabled/unavailable entity, dynamic templates, reuse of old Entity ID by a different registry identity, chain rename and restore. Rename history provides a repair candidate, not itself proof of a safe replacement.

Basic workflow: read-only discovery → report/Repair with old ID, proposed current ID and specific affected objects → explicit user approval → verify current configuration, use supported HA mechanism and check result. Do not automatically rewrite YAML, .storage or dynamic templates. Specific API, change tracking, support for YAML vs UI configuration, reload and rollback will be part of 2.0.0 design. Detection of all dynamically assembled references cannot be guaranteed.

Architectural requirement for 0.9.x: separate modules, shared read-only lifecycle interface where actually needed, no assumption that all EHM operations are history jobs. Inspector will not be a reason to change existing Migrator/Orphanic safety rules or postpone 1.0.0.

## 8. Before starting the next build

Open this document, verify current HEAD, read relevant source code, confirm specific design and approve build. Do not carry forward obsolete proposals from old checkpoint: **global gate, scan outside Worker, RAM-only cache, no per-ID protected set now**. Documentation of further proposals is not authorization to implement. Next step is discussion of Orphanic Deletion / shared Worker design for 0.9.0.
