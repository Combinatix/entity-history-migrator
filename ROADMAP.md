# Roadmap

**Current source:** 0.8.23 (feature branch, verified development baseline; not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-05

This is the single authoritative plan of future versions. It is a living document: update the relevant milestone in place rather than appending competing plans. Dates and exact patch/build numbers are not committed unless explicitly agreed. A planned milestone is not authorization to implement, build, merge or release it.

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | 0.8.23 development baseline accepted for handover; remaining end-to-end safety tests tracked in TESTS |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | Agreed direction; design and implementation pending |
| 0.10.x | Orphanic history deletion using the shared Worker | Provisionally planned after 0.9.x |
| 1.0.0 | First stable public release with both modules, including Orphanic Deletion | Pending both milestones and release validation |
| 1.x | Maintenance and incremental improvements | Future |
| 2.0.0 | Reference Inspector as a separate module and HA Device | Future |

## 0.9.x — History ownership

- Proven same stable registry identity: safe automatic migration; foreign or unknown ownership: Conflict Repair, even without temporal overlap.
- Detect conflicts on Create, Rename and Restore, including target-only history. Reuse the existing conflict resolution mechanism.
- Aggregate Migrator Repairs by problem type rather than per entity, with individual and bulk resolution in the native HA UI ([Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3)). Final grouping, navigation, bulk-action eligibility and approval details remain open; see the architecture document.
- Retain the separate database-only Ledger and extend ownership lookup across registry identities; record interval/event metadata, not attributes on every sample.
- Clarify Ledger terminology: `logical_entity_id` → `original_entity_id`, `physical_entity_id` → `stored_entity_id` ([Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4)). Deferred to a later build, explicitly not the next build; exact version and backward-compatible migration design require approval.
- Preserve the shared history-operation lock introduced in 0.8.19: Worker, Registry Listener, startup reconciliation and Repairs serialize history mutations without adding a persistent queue. Preserve Timeline and Journal in HA storage, auditability, legacy data compatibility and recovery.
- Resolve Merge eligibility, Ignore scope, ownership transfer, archive and upgrade semantics before implementation; do not treat these open proposals as approved.
- Verify Issue #2 and existing migration/deletion/restoration workflows against the acceptance matrix in the checkpoint. Orphanic remains a read-only detector; no actual Orphanic Delete in 0.9.x.

## 0.10.x — Orphanic Deletion (provisional)

- Implement actual deletion of explicitly selected orphaned Entity IDs through the shared Worker, with Migrator priority and global gate. Scan remains an independent read-only task.
- Review the earlier deletion design against the revised Ledger, including metadata consequences, stale approvals, exact scope, verification, failure and restart behavior.
- Validate destructive operations in an isolated bucket before release. Queue persistence, pause/abort, recovery and exact approval semantics remain open.

## 1.0.0 — First stable public release

Release only after 0.9.x and 0.10.x are complete and verified. Complete installation/upgrade/safety documentation, supported HA version and packaging checks, test register and known limitations. Main merge, tag and release require explicit approval; HACS submission/publication is a separate action.

## 1.x — Maintenance

Doctor (failure diagnostics and health checks) and additional Developer Action tests are deferred until needed; they are not prerequisites for Orphanic Deletion. No new Settings or logger levels are planned for this milestone.

Bug fixes, optimizations and incremental improvements. Track concrete candidates in GitHub Issues; schedule only when agreed.

## 2.0.0 — Reference Inspector

Separate module and Device for identifying broken Entity ID references after lifecycle changes, with read-only discovery and explicit user-approved repairs. No automatic blanket rewriting of configuration. Not a prerequisite for 1.0.0. Detailed design deferred.

## Related documents

- [Architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md)
- [Current development checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — 0.8.23 handover, runtime evidence and remaining verification.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
