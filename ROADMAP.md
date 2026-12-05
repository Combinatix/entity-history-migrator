# Roadmap

**Current source:** 0.8.23 (feature branch, verified development baseline; not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-05

This is the authoritative plan of future versions. See [CONTRIBUTING](CONTRIBUTING.md) for milestone maintenance and approval rules.

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | 0.8.23 development baseline accepted for handover; remaining end-to-end safety tests tracked in TESTS |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | Agreed direction; design and implementation pending |
| 0.10.x | Orphanic history deletion using the shared Worker | Provisionally planned after 0.9.x |
| 1.0.0 | First stable public release with both modules, including Orphanic Deletion | Pending both milestones and release validation |
| 1.x | Maintenance and incremental improvements | Future |
| 2.0.0 | Reference Inspector as a separate module and HA Device | Future |

## 0.9.x — History ownership

- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2): detect foreign or unknown history on Create, Rename and Restore, including non-overlapping and target-only history. Proven same-identity history may migrate automatically only when safe.
- [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Migrator Repairs by problem type with individual and bulk resolution in the native HA UI.
- [Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4): Ledger terminology change deferred beyond the next build; exact version and compatibility design require approval.
- Retain the database-only Ledger and shared history lock. Resolve ownership transfer, legacy evidence, Merge, Ignore, archive, recovery and upgrade rules before implementation.
- Complete the ownership acceptance matrix and existing migration/deletion/restoration regressions. Orphanic remains read-only.

Technical requirements and open decisions: [architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md).

## 0.10.x — Orphanic Deletion (provisional)

- Implement actual deletion of explicitly selected orphaned Entity IDs through the shared Worker, with Migrator priority and global gate. Scan remains an independent read-only task.
- Review the earlier [Orphanic deletion design](docs/ORPHANIC.md#planned-deletion--not-implemented) against the revised Ledger. Queue persistence, pause/abort, recovery and exact approval semantics remain open.
- Validate destructive operations in an isolated bucket before release.

## 1.0.0 — First stable public release

Release only after 0.9.x and 0.10.x are complete and verified. Complete installation/upgrade/safety documentation, supported HA version and packaging checks, test register and known limitations. Follow the release approval rules in [CONTRIBUTING](CONTRIBUTING.md#5-version-and-release-housekeeping).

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
