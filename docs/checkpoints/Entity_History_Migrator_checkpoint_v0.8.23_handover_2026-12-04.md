# Checkpoint — 0.8.23 handover before the ownership revision (2026-12-04)

## Source and project status

- Repo `Combinatix/entity-history-migrator`, branch `feature/orphanic-0.8.0`.
- Version **0.8.23**, exact source commit [6df884b32633f492e8a910dd59eae8028d35f170](https://github.com/Combinatix/entity-history-migrator/commit/6df884b32633f492e8a910dd59eae8028d35f170), tree `6b28c2109d33daa58cdafd02119ccc99feb2a42a`.
- [Build ZIP](https://github.com/Combinatix/entity-history-migrator/archive/6df884b32633f492e8a910dd59eae8028d35f170.zip), [CI 47429614478](https://github.com/Combinatix/entity-history-migrator/actions/runs/47429614478) — validate and native-ha-compatibility PASS.
- Documentation handover does not change the source build, version, main, tag or release. Last stable packaged baseline: 0.7.13.
- Continue from [0.8.22 cleanup](Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) and the [ownership revision](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md); historical checkpoints are immutable. The living plan is [ROADMAP](../../ROADMAP.md), conventions [CONTRIBUTING](../../CONTRIBUTING.md) and [architecture](../DEVELOPER_GUIDE.md)[^guide-move].

## Completed development baseline

- Migrator and read-only Orphanic Scanner are two HA Devices with a shared backend. Orphanic Delete remains an informational dialog; scanning does not determine ownership, uses Registry + State Machine, RAM cache and per-storage Ignore List. Global gate and generation invalidation, manual Scan/Recheck/Clear.
- Timeline records Rename/Delete/Restore and stable Registry ID; Journal records migration processing and Delete decision requests; Ledger is database-only evidence of intervals and physical location. Persistent formats unchanged.
- Since 0.8.19 shared history_lock across Worker, Registry Listener, startup and Repairs; executor writes finish before release on cancellation. Worker lifecycle lock retained. Poll 5 s, inter-job delay 10 s.
- 0.8.21: Developer Action run_test (admin, Trace logging), six synthetic tests with all. Routine successful production lock traces suppressed; WAIT/CANCELLED and abnormal releases retained. Doctor and additional diagnostics deferred; no new Settings or logger levels.
- 0.8.22: RAM index for Journal reconciliation; positive evidence of deleted marker + completed Keep/Delete without a Journal request permits skipping reconstruction, otherwise original recovery. Positive evidence loaded once per Registry identity. Archive ID validation against Registry and State Machine before writes, diagnostic fail-stop, Node 24 CI.
- 0.8.23: separate SETUP/UNLOAD START/DONE, monotonic duration, UNLOAD FAILED on false platform unload result; separator at setup start. Separate Worker START/STOP.

## 0.8.23 verification and measurement baseline

| Check | Result |
|---|---|
| CI validate / native-ha-compatibility | PASS / PASS |
| Runtime run_test: all | 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.017 s |
| Core restart, SETUP | 3.054 s |
| Native Reload config entry, SETUP 1 | 2.319 s |
| Native Reload config entry, SETUP 2 | 2.391 s |
| Mean of two idle reload setups | 2.355 s |
| UNLOAD callback | 0.002 s both |
| Full reload, UNLOAD START → SETUP DONE | 2.324 s / 2.395 s |

Runtime log confirms UNLOAD START → UNLOAD DONE → WORKER STOP → SETUP START → three Restoration messages → WORKER START → SETUP DONE. Worker stops outside the unload callback. Tests include deliberate exceptions/cancellation, not actual concurrent database writes. Previous 0.8.22 also passed both CI jobs and 6/6 runtime tests. See [TESTS](../../TESTS.md) for historical verification of 0.8.19–0.8.23. CPU and actual DB query counts not measured. The old 4.607 s interval in 0.8.20 starts at a different visible event; precise speedup cannot be inferred. The status of all unresolved Repairs, crash recovery and concurrent DB write/reload scenarios are not fully runtime verified.

## Next phase — 0.9.x, ownership

**Issue #2**: when an Entity ID is reused, existing foreign/unknown history may escape detection even if the original source has zero records. Confirmed implementation gap; detailed reproduction and test matrix in the [ownership checkpoint](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md).

- Existing Deletion Repair deliberately includes only proven history: unknown or archived history remains untouched. Preserve this safety rule. However, unknown history must be considered when detecting a conflict on Entity ID reuse; this does not imply automatic Delete or ownership transfer.
- Agreed direction: stable registry identity, half-open UTC intervals; proven same identity permits safe automatic migration; foreign/unknown history requires Conflict Repair even without temporal overlap. Create/Rename/Restore, target-only/zero-source, cross-identity Ledger lookup.
- Open before implementation: legacy proof, ownership transfer, archive/tombstones, overlap/Merge collision and unit rules, Ignore scope, storage_identity for migration Journal, recovery/revalidation and concurrency. Do not add per-sample registry metadata or a second persistent Ledger. Check preservation of additional tags during COPY.
- Actual DB tests in disposable bucket: exact timestamps, values, measurements, fields/tags, physical locations, Ledger, zero-source, reuse, recovery, stale archive target, explicit scope. Do not claim count verification proves value equality or that history_lock protects against external writers.
- 0.10.x: Orphanic Deletion after ownership revision through shared Worker, explicit scope and warning, revalidation, verification, rescan; durability/recovery rules remain open. 1.0.0 only after both phases and release validation; Reference Inspector later in 2.0.0. Doctor deferred.

## Handover and documentation cleanup

- Obsolete `docs/ORPHANIK_RECHECK.md` from 0.7.12 replaced by the single current [ORPHANIC_RECHECK.md](../DEVELOPER_GUIDE.md#orphanic)[^orphanic-move]. Original proposal remains in Git history and historical checkpoints. FUT-015 link updated, original context preserved. No source files or historical checkpoints removed.
- Repo inventory contains no obvious runtime logs, temporary build artifacts or redundant additional copies of living documentation. Full unused-function audit not completed; assets, HA entrypoints, translations, test scripts and historical snapshots are not candidates for blind deletion.
- Moving to 0.9.x design does not approve any particular build. Always confirm scope/version according to CONTRIBUTING before changes. Priority: ownership → Orphanic Deletion, not additional unrelated diagnostics.

[^guide-move]: Documentation note (2026-12-05): `docs/EHM_Architecture_and_Ownership_Rules.md` was consolidated into [DEVELOPER_GUIDE.md](../DEVELOPER_GUIDE.md).

[^orphanic-move]: Documentation note (2026-12-05): the historical Orphanik proposal and the later `docs/ORPHANIC_RECHECK.md` and `docs/ORPHANIC.md` have been superseded by [DEVELOPER_GUIDE.md — Orphanic](../DEVELOPER_GUIDE.md#orphanic). The original documents remain in Git history; the statement above records the earlier consolidation.
