# Roadmap

**Current source:** 0.9.3 (ownership infrastructure test build, not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-06

Milestone scope and status. Approval rules: [CONTRIBUTING](CONTRIBUTING.md).

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | Baseline accepted; end-to-end safety tests pending |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | 0.9.3 selected runtime regressions passed; corrected CI and full DB verification pending |
| 0.10.x | Orphanic history deletion using the shared Worker | Provisionally planned after 0.9.x |
| 1.0.0 | First stable public release with both modules, including Orphanic Deletion | Pending both milestones and release validation |
| 1.x | Maintenance and incremental improvements | Future |
| 2.0.0 | Reference Inspector as a separate module and HA Device | Future |

## 0.9.x — History ownership

0.9.0 established persistent lifecycle tracking; recorded runtime evidence includes the 11/11 synthetic suite, startup/reload, live Create/Rename/Delete/Restore and a reconciled offline Rename. 0.9.1 adds global monitoring coverage, Known/Unknown interval partitioning and four isolated diagnostics. Selected 0.9.1 runtime checks passed (see [TESTS](TESTS.md)); crash recovery, offline Delete/Restore and full database safety verification remain open. Full ownership analysis and conflict resolution remain pending.

- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2): detect foreign or unknown history on Create, Rename and Restore, including non-overlapping and target-only history. Proven same-identity history may migrate automatically only when safe.
- [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Migrator Repairs by problem type with individual and bulk resolution in the native HA UI.
- [Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4): Ledger terminology change deferred beyond the next build; exact version and compatibility design require approval.
- Retain the database-only Ledger and shared history lock. The agreed ownership and resolution rules are in the Developer Guide. Concrete data formats, backend scope, recovery and implementation still require review.
- Verify ownership and migration/deletion/restoration regressions. Orphanic remains read-only.

### 0.9.2 — Infrastructure & Refactoring (initial clean-start build)

Agreed development-only clean start: archive the existing database Ledger using an explicit temporary administrator Action, back up and remove only Timeline, Journal and Monitoring stores while EHM is stopped, preserve measurement history and the Orphanic Ignore List. Treat existing data as pre-baseline, with no imported ownership. Use this as a fresh metadata installation test; a full integration installation test is separate. No automatic reset or downgrade/legacy conversion.

The transition build archived the active Ledger; the owner confirmed the three old stores were removed and the Ignore List retained. 0.9.2 removes the temporary Action, obsolete Timeline/Journal conversion, legacy Ledger bootstrap/replay and missing-plan fallback. It consolidates write claims, requires observed monitoring coverage, rejects old metadata, checks the active Ledger before accepting a fresh Timeline and cleans only stale Migrator issues. Existing active migration behavior remains otherwise unchanged. Selected runtime regressions passed: clean start, 15/15 diagnostics, reloads, repeated Rename, Delete/Keep/Restore, post-Restore Rename and Orphanic Scan/Ignore. See [TESTS](TESTS.md#092--runtime-regression-evidence-2026-12-06) for exact evidence and remaining gaps. Full safety acceptance is still pending.

### 0.9.3 — Ownership Infrastructure (test build)

Owner-approved build (2026-12-06). Add entity/time Known/Unknown/Foreign scope structures, cross-identity physical Ledger lookup, durable unchecked gap candidates, and Merge operation planning metadata. Use the existing HA instance ID in the Ledger measurement name `_ehm_ledger_{ha_instance_id}`; initialize it at Setup. No additional UUID or per-operation database identity fields. Keep the existing deletion-request and Orphanic storage identity checks. No automated old Ledger conversion or deletion; manual clean start of active EHM metadata is approved for this development cutover. Missing expected marker with existing local metadata fails setup; full Ledger Identity Mismatch handling is deferred.

Compatible units belong to one history scope; no measurement-scoped migration or Ledger partitioning. Preserve all original measurements and use Flux's default tag inference rather than a restricted tag list. A separate disposable-bucket COPY/DELETE test is provided; complete content verification remains pending. Selected runtime tests passed: clean start, marker verification on reload, 15/15 diagnostics, Rename, Delete, and preservation of 12 counter values in an unmonitored gap with three persisted unchecked scopes. Native CI requires re-verification after a test-only fix. See [TESTS](TESTS.md#093--ownership-infrastructure-runtime-evidence-2026-12-06). New conflict rules, gap evaluation, ownership transfer, and aggregated Repairs are not activated.

### 0.9.4 — Ownership & Conflict Resolution (planned)

Activate ownership analysis on Create, Rename and Restore, including zero-source and non-overlapping history. Evaluate relevant monitoring gaps, offer pre-baseline Rename decisions, detect Entity ID reuse, implement Merge/Rename/Archive/Delete resolutions and ownership transfers, and re-analyze before migration. Remove Migrator Ignore. Verify actual database behavior in an isolated bucket. Review Ledger Identity Mismatch handling and remaining recovery/safety design before activation. Include the actual Ledger measurement name in both initialization and verification trace messages (owner-requested). Exact build scope requires approval.

### 0.9.5 — Aggregated Migrator Repairs (provisional next build)

Aggregate by problem type while preserving individual scopes and decisions. Retain independent Orphanic scanning and the existing global gate; register successfully archived aliases through the existing Orphanic Ignore List as part of the archive implementation. Final 0.9.x regression testing. The split after 0.9.3 is provisional; exact build scope requires approval.

Technical requirements and open implementation decisions: [Developer Guide](docs/DEVELOPER_GUIDE.md#planned-architecture-changes).

## 0.10.x — Orphanic Deletion (provisional)

- Implement actual deletion of explicitly selected orphaned Entity IDs through the shared Worker, with Migrator priority and global gate. Scan remains an independent read-only task.
- Review the earlier [Orphanic deletion design](docs/DEVELOPER_GUIDE.md#010x--orphanic-deletion) against the revised Ledger. Queue persistence, pause/abort, recovery and exact approval semantics remain open.
- Validate destructive operations in an isolated bucket before release.

## 1.0.0 — First stable public release

Requires verified 0.9.x and 0.10.x, installation/upgrade/safety documentation, supported HA version, packaging checks, test register and known limitations. Follow the release approval rules in [CONTRIBUTING](CONTRIBUTING.md#5-version-and-release-housekeeping).

## 1.x — Maintenance

Bug fixes, optimization and incremental improvements. Doctor (failure diagnostics, health checks) and additional Developer Action tests are deferred; not prerequisites for Orphanic Deletion. No new Settings or logger levels planned. Schedule issues only after agreement.

## 2.0.0 — Reference Inspector

Separate module and HA device to detect broken Entity ID references after lifecycle changes. Read-only discovery; explicit approval for repairs; no blanket configuration rewrite. Detailed design deferred; not a 1.0.0 prerequisite.

## Future modules and capabilities (unscheduled)

- **Convertor:** separate HA device/module for historical unit conversion, including numerical value conversion between compatible units. Migrator preserves original measurements; no conversion in 0.9.x.
- **Undo Merge:** future possibility only, where retained operation metadata and current physical history allow safe separation. No per-record backup or promise of reversibility.

## Related documents

- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [Current development checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.3_handover_2026-12-06.md) — 0.9.3 handover and preparation for 0.9.4.
- [0.8.23 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — historical synchronization baseline.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
