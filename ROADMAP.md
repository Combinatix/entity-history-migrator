# Roadmap

**Current source:** 0.9.5.9 (component interface refactoring, not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-14

Milestone scope and status. Approval rules: [CONTRIBUTING](CONTRIBUTING.md).

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | Baseline accepted; end-to-end safety tests pending |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | 0.9.5.6 verified development baseline; 0.9.5.8 CI and live E2E 14/14 passed; 0.9.5.9 CI and five selected installed E2E scenarios passed; remaining acceptance and new OA design pending |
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

Historical milestone: completed the explicitly approved development clean start and removed obsolete metadata conversion and missing-plan fallback. See [CHANGELOG](CHANGELOG.md) and [TESTS](TESTS.md#092--runtime-regression-evidence-2026-12-06). Do not repeat the historical cutover for a routine upgrade.

### 0.9.3 — Ownership Infrastructure (test build)

Historical milestone: instance-specific Ledger, Known/Unknown/Foreign infrastructure and unchecked monitoring gap candidates. See [CHANGELOG](CHANGELOG.md) and [TESTS](TESTS.md#093--ownership-infrastructure-runtime-evidence-2026-12-06). The full conflict policy remains deferred.

### 0.9.4 — Segment-based Ledger (milestone build)

Completed foundation: immutable whole-segment identities, revision-based Ledger, durable Journal plans, storage-schema admission and recovery protections. Merge remains disabled. Technical specification: [Developer Guide](docs/DEVELOPER_GUIDE.md#094--ledger-ownership-transfer). Historical dev.1–dev.4 changes and tests are in CHANGELOG and TESTS; the [source review](docs/REVIEW_0.9.4-dev.3_2026-12-09.md) records remaining risks. The known foreign-target rejection (EH-072) and non-overlapping target-history limitation remain open under Issue #2. No weakening of the existing protection guard.

Previously agreed clean shutdown monitoring stop and event-driven diagnostic state publication remain deferred, with the 60-second heartbeat retained.

### 0.9.4.1 — Orphanic diagnostics

Historical diagnostic service build; superseded by the CI/runtime separation in 0.9.4.2. See CHANGELOG and TESTS.

### 0.9.4.2 — Diagnostic architecture refactoring

Separate synthetic tests in CI from the live-instance lock probe. Development test policy: [CONTRIBUTING](CONTRIBUTING.md#ci-versus-installed-diagnostics).

### 0.9.4.3 — Automated end-to-end diagnostics

Original installed reference baseline with all fourteen live E2E scenarios passing, including verified fixture cleanup. See [TESTS](TESTS.md#0943--runtime-e2e-evidence-2026-12-10). This is the implementation reference for the restored baseline below; no release acceptance is implied.

### Journal & Ledger CI extensions (planned)

Extend CI coverage of durable publication, cancellation, failure isolation, detached snapshots, segment revisions, immutable bounds, ownership and exclusive scopes. Do not expose synthetic tests as runtime Actions. Runtime probes must address actual installation-specific state or resources; new probes and exact build scope require owner approval. Worker decision tests await the revised ownership design.

### 0.9.5 — Ownership & Conflict Resolution (staged implementation)

The functional milestone remains unchanged: handle ownership on Create, Rename and Restore; resolve target conflicts before Unknown source decisions; enable safe whole-segment adoption, Archive/Delete and conditional Merge under the agreed rules. The authoritative design is [Developer Guide](docs/DEVELOPER_GUIDE.md#095--ownership-analysis-and-decision-rules). Exact implementation requires separate owner approval.

### 0.9.5–0.9.5.5 — Discontinued exploratory OA implementation

The monolithic full-history OA was implemented and independently count-verified in two installed observations, but is no longer the production interface under consideration. Preserve historical source, tests and results in Git, CHANGELOG, TESTS and the [architecture checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md). Do not treat successful diagnostic tests as proof of the required production architecture.

### 0.9.5.6 — Baseline restoration and stabilization

Owner-approved return to the tested 0.9.4.3 integration and active regression code without rewriting Git history. Retain all original live diagnostic Actions and the unchanged GitHub Actions workflow. Remove the exploratory OA from the active implementation. No new ownership logic, schema changes or Merge activation. Verified on 2026-12-11: exact-source CI, installed lock probe and all fourteen live E2E scenarios passed; see ST-035 in TESTS for evidence, accepted frontend limitation and untested cases. Accepted as the development starting point, not a release.

### 0.9.5.7 — Single integration version source

Owner-approved service build: derive runtime version from manifest, update validation and establish the Build Checklist. No ownership or migration changes. CI and installed acceptance: ST-036 in TESTS.

### 0.9.5.8 — Migrator architecture refactoring

Owner-approved separation of lifecycle detection, Migrator coordination and Journal-driven Worker execution. Preserve the existing single processing loop, priority, locks, recovery, schemas and all functional behavior. See the [Developer Guide](docs/DEVELOPER_GUIDE.md#migrator-manager-and-worker) and ST-037 in TESTS. New ownership analysis and decision rules remain deferred.

CI and installed setup, lock probe and all fourteen live E2E scenarios passed on 2026-12-14 (ST-037). Controlled interruption/restart in an installed disposable test environment remains pending.

### 0.9.5.9 — Component interface refactoring

Owner-approved service build: remove redundant TimelineError, separate Manager/Worker engine loggers and introduce shared RepairDecision and WorkerInstruction enums with context-specific validation. Preserve the existing stored Journal string values and schema, state machine, operation identity, write plans, Ledger, locks and migration/recovery rules. See the [Developer Guide](docs/DEVELOPER_GUIDE.md#migrator-manager-and-worker) and ST-038 in TESTS. Exact-source CI/package, installed setup/reload, lock probe and five selected E2E scenarios passed (ST-038). Full installed suite, conflict Repairs and controlled interruption/restart remain open for this candidate. JournalStatus conversion is explicitly out of scope. E2E frontend timeout resolution and new OA remain separate. No reset for valid current-format metadata.

### E2E diagnostic usability (agreed direction; version and implementation not yet approved)

Group related existing scenarios into selectable suites: `migrator.rename` (normal, repeated, back and rapid), `migrator.delete` (Delete and Keep), `migrator.restore` (Restore and Restore/Rename), `orphanic.scan` (Scan and Invalidation), `orphanic.ignore` (Ignore/Unignore), `orphanic.clear` (Clear and Clear Selected), `orphanic.restore`, plus `all`. These are provisional names for seven selectable groups, not deletion of existing coverage. Orphanic rename/deletion groups may be added when those capabilities exist; actual Orphanic deletion is not implemented. Reuse fixtures within a group only where independent assertions, cleanup and failure isolation remain sound; retain per-scenario verdicts. Do not trade safety for speed.

Remove frontend response timeout dependency: design a tracked HA background diagnostic task, immediate run ID/RUNNING acknowledgment, progress and last result reporting, serialized admission, unload/cancellation handling and safe fixture retention on failure. Exact Action/result interface, sensor or alternative reporting, persistence, lifecycle and test scope require separate approval. No new build, test execution or new persistent store is authorized by this plan.

### Next ownership design (version not yet approved)

Design the replacement OA from actual callers; see [ownership analysis design](docs/DEVELOPER_GUIDE.md#ownership-analysis-design--open) for the agreed boundaries and open interface decisions. Review exact timestamp comparison improvements separately. Obtain approval of the concrete design, scope and version before any implementation.

### 0.9.6 — Aggregated Migrator Repairs (provisional)

Aggregate by problem type while preserving individual scopes, decisions and one active problem per Registry Entry ID. Retain independent Orphanic scanning and the existing global gate; archive registration in the Orphanic Ignore List belongs to the archive implementation in 0.9.5. Final 0.9.x regression testing. Exact build scope requires approval.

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

- **Monitoring-gap optimization:** review safe reduction of unnecessary fragmentation across empty restart gaps without weakening evidence, immutable segment boundaries or write safety. No scheduled version.

- **Convertor:** separate HA device/module for historical unit conversion, including numerical value conversion between compatible units. Migrator preserves original measurements; no conversion in 0.9.x.
- **Operation History:** shared Migrator/Orphanic configuration menu view derived from existing Journal and Ledger evidence; no new persistent store. Future Undo actions, including Undo Merge, only where current physical history and retained evidence permit safe separation. No per-record backup or promise of reversibility. See [Developer Guide](docs/DEVELOPER_GUIDE.md#future--operation-history).

## Related documents

- [Current development checkpoint — 0.9.5.9](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.9_2026-12-14.md) — source audit, verified CI and installed evidence, limitations and next steps.
- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [Historical handover — ownership architecture review](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) — reasons for the abandoned implementation, verified 0.9.5.5 evidence and design questions; the 0.9.5.6 restoration above supersedes its previously open baseline decision.
- [0.9.3 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.3_handover_2026-12-06.md) — historical handover and preparation for 0.9.4.
- [0.8.23 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — historical synchronization baseline.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
