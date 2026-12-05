# Checkpoint — end of the 0.8.x phase (2026-12-04)

## Source baseline

- Repository: `Combinatix/entity-history-migrator`, branch `feature/orphanic-0.8.0`.
- Version 0.8.22, source commit [f68b78a7e35c116b520f42709c66180c9f58b8c8](https://github.com/Combinatix/entity-history-migrator/commit/f68b78a7e35c116b520f42709c66180c9f58b8c8), tree `49ccb111bd5826465cd35bf95ac5def37c175aab`.
- [Source build ZIP](https://github.com/Combinatix/entity-history-migrator/archive/f68b78a7e35c116b520f42709c66180c9f58b8c8.zip), [CI](https://github.com/Combinatix/entity-history-migrator/actions/runs/47426467011).
- Main/release remain unchanged. Last stable packaged baseline: 0.7.13.
- The documentation commit following this source does not constitute another build.

## Test evidence

0.8.20 CI: both jobs PASS; runtime lock_contention 5/5 tasks, peak_active=1.
0.8.21 CI: both jobs PASS (47423284892); user supplied Action all result: 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.011 s, stress 20 tasks / 200 operations, peak_active=1; two executor cancellation requests and follower entry after completion. This is not a real concurrent database mutation.
0.8.22 CI at checkpoint creation: native-ha-compatibility: in_progress; validate: success. Runtime not yet verified. Startup time after the change and CPU usage not measured.

## Closing 0.8.x — candidate, subject to verification

- Preserve separation of Migrator and Orphanic Scanner, shared backend and global history lock. Orphanic does not delete history yet.
- Developer Action run_test: all / six individual tests; after FAIL/ERROR remaining tests SKIP. Doctor (future failure diagnostics) and additional test functions deferred in favor of Orphanic Deletion.
- Trace logging Settings unchanged. Routine successful lock traces suppressed outside tests; WAIT/CANCELLED and abnormal releases retained.
- 0.8.22: Journal reconciliation uses a local RAM index; startup reads positive completion evidence once per Registry identity and skips reconstruction only for existing deleted marker + completed Keep/Delete without a Journal request. Ambiguous state retains original recovery. No new persistent formats.
- Archive alias rechecked against Registry and State Machine before writes; CI actions upgraded to Node 24. External concurrency is not atomically blocked.
- Verify restart (completed, unresolved and restored Delete), recovery, ordinary rename, Orphanic scan and run_test: all. Real destructive tests only in a disposable bucket. Move to 0.9.x after acceptance.

## Further direction and known gaps

The authoritative [ROADMAP](../../ROADMAP.md), [architecture](../DEVELOPER_GUIDE.md)[^guide-move], [test register](../../TESTS.md) and [ownership revision checkpoint](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) remain applicable. This does not change the agreed 0.9.x specification.

- 0.9.x: [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), cross-identity Ledger lookup, known vs foreign/unknown ownership, Create/Rename/Restore and zero source. Resolve storage_identity for migration Journal, ownership transfer, archive/tombstones, Merge collisions/units, Ignore and legacy evidence. Do not appropriate unknown history without consent. Check preservation of all relevant tags during COPY; do not treat count verification as proof of value equality.
- Preserve the original history lock; revalidate before destructive operations and ensure safe recovery. Actual registry/Worker/Repairs races, reload and crash recovery remain open. No wholesale refactoring or model changes without approval.
- 0.10.x: Orphanic Deletion through shared Worker with Migrator priority, explicit selection and exact scope, gate, Registry/State Machine and ownership checks, verification, recovery. Detailed rules after 0.9.x.
- 1.0.0: stable public release after acceptance of both phases. Doctor and Reference Inspector are not prerequisites. No merge/tag/release without approval.

[^guide-move]: Documentation note (2026-12-05): `docs/EHM_Architecture_and_Ownership_Rules.md` was consolidated into [DEVELOPER_GUIDE.md](../DEVELOPER_GUIDE.md). The historical statement is unchanged.
