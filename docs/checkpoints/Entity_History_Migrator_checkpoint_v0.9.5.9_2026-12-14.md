# Entity History Migrator — 0.9.5.9 development checkpoint

Date: 2026-12-14 (UTC). Documentation-only handover requested by the owner at the end of the session. No new build, release, reset or destructive test authorized.

## Repository and verified source

- Repository: `Combinatix/entity-history-migrator`.
- Working branch: `feature/ownership-0.9.0`.
- Installed candidate/version: **0.9.5.9 — Component Interface Refactoring**.
- Exact validated source and pre-checkpoint HEAD: [`8cbd8869214690e2856e0902621741c8a551a04f`](https://github.com/Combinatix/entity-history-migrator/commit/8cbd8869214690e2856e0902621741c8a551a04f).
- Source tree: `f79427296e05d25d49d35e88825dde2b536e0fed`.
- Parent: `bfde455d06705f0de3ec70b61df1818f8c26b7ec` (0.9.5.8 documentation-only descendant).
- Stable main unchanged: `410bd2bd090b0574cdb23f6ef3f9ff14216230e1`, stable packaged baseline 0.7.13. No merge or release.
- [Validate #183](https://github.com/Combinatix/entity-history-migrator/actions/runs/49407371915) and [exact-source package](https://github.com/Combinatix/entity-history-migrator/actions/runs/49407371915/artifacts/16817076051) verified. Artifact expires 2027-03-14; retain a local copy if needed. Documentation-only descendants are not the packaged source.

## Audit

Compared the exact candidate against its parent by recursive Git tree and inspected the changed integration source. Fifteen files changed: six integration files (enums, manifest, Manager, Journal, Worker, Migrator Repairs), four regression scripts and five living documentation files. No deleted paths; workflow, backend, Ledger, Timeline, Monitoring, storage reset, TraceLog, shared helpers, Orphanic, HA initialization and status constants are unchanged.

| Area | Finding |
|---|---|
| Ownership exception | Redundant Worker TimelineError removed; original OwnershipTimelineError propagates. A deleted final lifecycle is still rejected. Manager records a permanent analysis failure, not a transient retry. Worker preserves write failure handling. A type-checking-only AnalysisResult import in Journal was also corrected from Worker to Manager. |
| Logging | Manager engine category is .engine.manager, Worker remains .engine.worker. Registry logger and shared TraceLog category/file format remain as before; TraceLog debug output is still under .engine.worker. |
| RepairDecision | Shared StrEnum; conflict Delete/Archive/Ignore map to the original status values in Repairs; deletion decisions remain Keep/Delete. Merge is disabled. User decision and executable instruction are distinct concepts. |
| WorkerInstruction | Shared StrEnum; original persisted migration values ready/delete/custom_target unchanged. Manager maps deletion approval to KEEP_HISTORY or DELETE_HISTORY and Worker checks matching approval before invoking Ledger. DELETE_HISTORY value is runtime-only. |
| Journal and recovery | Plain string storage, schema 4, existing status constants and operation IDs, whole-segment scopes and recovery mappings retained. Unknown string interrupted migration instructions retain FAILED recovery. Invalid persisted deletion decisions now block Journal load, without implicit Keep or reset. No schema migration for valid metadata. |
| Execution and locking | Physical COPY/DELETE, verification markers, Ledger snapshots, operation identity, claim guards, sequential priority and shared lock lifetime are unchanged except equivalent enum comparisons and explicit rejection of invalid input. No second processing loop. |

No new critical regression identified in this source review or verified tests. This is not a proof of all runtime paths. Shared StrEnum values compare as strings (including overlapping values between enum types); current protection is the explicit allowed subset and context/approval checks, not strict nominal runtime typing. The existing journal validation is not a complete corrupt-record validator (Issue #10). For example, an unhashable malformed persisted write_operation can still fail recovery lookup rather than become a normal FAILED job; this is inherited and should not be misrepresented as fully covered by invalid-string tests. Do not silently normalize malformed approvals. No source modification recommended as part of this checkpoint.

## Validation and installed evidence

Authoritative detailed evidence: [TESTS.md, ST-038](../../TESTS.md#0959--component-interface-refactoring). Exact-source static, native HA and disposable InfluxDB jobs and package all PASS. The negative-path exceptions in the native log are deliberately induced. Non-blocking upload-artifact Node.js 20 deprecation warning remains a future CI maintenance item.

Owner-provided 0.9.5.9 installed setup/reload and lock probe PASS; existing Ledger verified, setup 0.981 s, peak active 1. Five selected E2E cases PASS, all cleanup_verified true: migration_rename, migration_delete, migration_keep, migration_restore and migration_restore_rename. This is **5 selected installed cases, not a new 14/14 run**. All fourteen scenarios passed on 0.9.5.8 (ST-037). Independent backup and bucket isolation, installed file hash and complete before/after comparison of unrelated production data are not established by the supplied evidence. No private raw logs, fixture identities or database metadata are committed.

Use 0.9.5.9 as the current development candidate for continuation; it is not a stable/public release or complete destructive-operation acceptance.

## Agreed architecture and remaining work

- Preserve the functioning architecture until a concrete need justifies a local change. Do not turn Worker or Registry Listener into classes solely for stylistic consistency. Maintain explicit component responsibilities and shared interfaces; do not mix functional changes with refactoring.
- Registry Listener captures and records facts; EntityTimeline persists lifecycle observations; MigratorManager coordinates analysis and the single sequential dispatch loop; Journal is durable approval/work state; Worker validates and executes; Backend owns database access; Orphanic scans independently under the existing gate.
- The intended future Manager centralizes policy and interpretation of Repair decisions and determines what to do after execution results. Presently conflict Repairs still map decisions to Journal statuses, and the Manager does not implement a new per-error recovery policy. Worker must not reinterpret a failed approval or choose an alternative operation. Ordinary write failures are recorded and unrelated eligible jobs can continue; systemic Journal/monitoring failure blocks processing. Never automatically retry ambiguous physical writes.
- Keep existing JournalStatus constants; no broad enum conversion. Current shared RepairDecision/WorkerInstruction names and persisted values are the implemented contract. Future changes require separate design and approval.
- Replacement Ownership Analysis must be designed from concrete callers, not the discontinued monolithic OA. See [Developer Guide](../DEVELOPER_GUIDE.md#ownership-analysis-design--open). Preserve Known/Foreign/Unknown evidence, no automatic adoption or weakened guards, explicit approval and whole-segment provenance. Create/Restore analysis, complete target/source history decisions and ownership transfer are still pending.
- E2E grouping and frontend timeout resolution are agreed future directions; see [ROADMAP](../../ROADMAP.md#e2e-diagnostic-usability-agreed-direction-version-and-implementation-not-yet-approved). Reduce selectable groups, not scenario coverage. Grouped fixtures must retain per-scenario evidence and cleanup checks. Background execution/progress needs an explicit lifecycle and result contract; do not start implementation without approval.
- Unverified installed paths: native conflict Repairs (Delete, Archive, Ignore), native deletion Repair confirmation, nine unrun E2E scenarios on 0.9.5.9, controlled interruption/restart and reload during a physical write. Verify only with an independent backup and disposable bucket. Existing tracked foreign-target rejection/non-overlap limitation (Issue #2), exact per-operation content verification (#5), storage identity (#6), crash recovery (#7), lifecycle change during writes (#8), failed recovery UI (#9), record validation (#10) and capability enforcement (#11) remain open. No automatic release.

## Resume

Read [AGENTS](../../AGENTS.md), [CONTRIBUTING](../../CONTRIBUTING.md), [ROADMAP](../../ROADMAP.md), [Developer Guide](../DEVELOPER_GUIDE.md), relevant [TESTS](../../TESTS.md) and open issues. Verify branch HEAD, exact source and manifest. Discuss whether the next approved build addresses diagnostic usability or ownership design; do not infer a next version or implementation approval from this checkpoint.
