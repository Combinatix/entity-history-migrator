# Roadmap

**Current source:** 0.9.5.3 (ownership interval compatibility, not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-10

Milestone scope and status. Approval rules: [CONTRIBUTING](CONTRIBUTING.md).

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | Baseline accepted; end-to-end safety tests pending |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | 0.9.3 selected runtime regressions and corrected CI passed; full DB verification pending |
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

Compatible units belong to one history scope; no measurement-scoped migration or Ledger partitioning. Preserve all original measurements and use Flux's default tag inference rather than a restricted tag list. A separate disposable-bucket COPY/DELETE test is provided; complete content verification remains pending. Selected runtime tests passed: clean start, marker verification on reload, 15/15 diagnostics, Rename, Delete, and preservation of 12 counter values in an unmonitored gap with three persisted unchecked scopes. Both static and native CI passed after the test-only fix. See [TESTS](TESTS.md#093--ownership-infrastructure-runtime-evidence-2026-12-06). New conflict rules, gap evaluation, ownership transfer, and aggregated Repairs are not activated.

### 0.9.4 — Segment-based Ledger (milestone build)

Owner approved the non-dev milestone build on 2026-12-09 after selected dev.4 runtime regressions passed. See [TESTS](TESTS.md#094-dev4--runtime-evidence-2026-12-09). The exact milestone package passed CI and installation; see TESTS. The previously approved 1-second inter-job delay and clarified Clear Scan log are included; schemas remain unchanged. No main merge or public release. The owner also agreed to clean monitoring stop on HA shutdown (retain 60-second heartbeat) and event-driven diagnostic state publication instead of polling. Both remain planned for subsequent refactoring, not included in 0.9.4.

**Implementation checkpoint:** 0.9.4-dev.1 introduced the segment model and whole-segment Worker paths; all three CI jobs passed. The owner confirmed rejection of the old Journal on 2026-12-09. 0.9.4-dev.2 adds independently versioned metadata admission and confirmed Reset Repair with backup and coordinated dependencies. Merge stays disabled. CI passed for dev.2; selected HA runtime regressions passed, but opening the target conflict Repair failed. The approved dev.3 hotfix corrects the dialog and adds a regression test without schema or ownership changes. Corrected CI passed and the owner confirmed the existing Repair opens, with Merge disabled. Runtime Archive of a tracked foreign target was then rejected before physical writes by the Ledger overlap guard (EH-072). The old analysis labels target records as Unknown even when they have another proven owner. Preserve this guard and defer the functional resolution to the agreed 0.9.5 ownership workflow, rather than adding a bypass to 0.9.4. Conflict Delete and untracked-target Archive/Delete remain unverified in live HA; full acceptance is not claimed. See [TESTS](TESTS.md) for evidence and pending acceptance.

Owner-agreed scope split, 2026-12-08. First development build: **0.9.4-dev.1**. Isolate the Ledger refactor from the previously agreed ownership and conflict decision changes, which move to 0.9.5 below. Keep the existing user-facing decision logic wherever compatible with the new whole-segment model. Adapt existing Rename, deletion/Keep and restoration workflows and their recovery paths; do not activate the new conflict or Unknown-adoption rules in this build. **Temporarily disable Merge in both Repairs UI and Worker admission/execution**, including queued or stale approvals. Owner approved this development build on 2026-12-08; no release or main merge approval.

- Introduce the **segment-based Ledger**: append-only complete snapshots, immutable UUID `segment_id` and immutable half-open time bounds. The latest valid row for each segment determines its owner, physical location and state. Resolve latest state before filtering by owner or alias.
- Use `segment_state` (`normal`, `archived`, `deleted`) instead of `kind` for segment snapshots. Retain origin, current owner/location, `record_count`, unique row ID and write timestamp. The model supports future ownership transfer by appending a snapshot with the same segment UUID and new owner; activation is deferred to 0.9.5.
- Operate on whole segments only. Block operations requiring changes to existing segment boundaries; splitting and joining segments are deferred indefinitely. Merge adopts ownership, not segment boundaries.
- Start with an empty Ledger (initialization/schema marker only); no history inventory on installation. Materialize proven segments when relevant work requires them. Do not register untouched Unknown history; create a segment when explicitly adopting it in the future ownership build. Ledger takes precedence over Timeline/Monitoring fallback; verify physical records.
- Keep the Journal primarily responsible for Worker scheduling, approved plans and recovery. Use a distinct UUID `operation_id` shared by Journal and Ledger for each operation, not a Timeline revision ID. Add Journal `module` identification for future Orphanic jobs and shared Operation History. Preserve sufficient evidence for future Undo Merge without turning the Journal into a second ownership authority.
- Add integer `segment_revision` starting at 1; each changed snapshot increments it. Resolve latest valid state by revision rather than clock time. The combination of segment UUID and revision must be unique. Keep the creation timestamp for human-readable audit information. Persist planned UUIDs/revisions in Journal before writes and reuse them on retry; reject conflicting snapshots or unsafe recovery.
- Preserve initialization/schema and operation intent/completion evidence separately from segment snapshots within the same Ledger measurement. Preserve current recovery protections. Verify physical outcomes before appending resulting snapshots, then mark the Journal job complete; on interruption resume only verifiably safe steps, otherwise stop. Exact marker encoding and implementation details remain to be reviewed. See [Developer Guide](docs/DEVELOPER_GUIDE.md#094--ledger-ownership-transfer).
- Version every persistent EHM schema; block incompatible startup with an explicit Reset Repair, backup and dependency/recovery checks. No legacy conversions or unattended reset.
- Include actual Ledger measurement name in initialization/verification trace messages. Verify fresh setup, schema rejection/reset safety, repeated Rename, deletion/Keep/Restore, reload/crash recovery, duplicate prevention, unchanged Unknown history, blocked partial operations and disabled Merge. Verify exact content and collision safety in a disposable bucket before enabling writes. Identify and back up incompatible stores before installation; no legacy conversion or automatic destructive reset.

**Source review (2026-12-09):** [0.9.4-dev.3 review and simplification proposals](docs/REVIEW_0.9.4-dev.3_2026-12-09.md). The review records source-level defects, parameter-contract limitations and duplication, with proposed regression coverage. Owner approved the dev.4 refactoring build on 2026-12-09. It consolidates Worker dispatch and Repair review, stages and verifies Journal saves, unifies active statuses, distinguishes deterministic Ledger recovery blockers from transient failures, allows fresh review of provably unstarted stale deletion approvals, restores failed Keep Repairs, strengthens reset evidence pairing and batches segment revision lookups. Schemas and legacy conflict policy are unchanged. CI and HA acceptance remain pending at source commit. Full interrupted-operation recovery across a changed lifecycle, exact per-operation content verification, and the agreed 0.9.5 ownership/target resolution remain open.

### 0.9.4.1 — Orphanic diagnostics

Owner-approved service build: extend the existing diagnostic Action with eight isolated Orphanic scenarios, exercising the real manager against synthetic Registry, State Machine, Repairs, backend and JSON Store interfaces. No change to production migration, ownership, scheduling or persistence schemas. Exact-source CI and HA runtime verification passed (23/23; see TESTS). Superseded by the CI/runtime separation below.

### 0.9.4.2 — Diagnostic architecture refactoring

Owner-approved 2026-12-10: keep algorithmic and synthetic tests in CI, not installed Action code. Retain the live-instance shared history lock contention probe; relocate the remaining 22 routines without weakening their assertions. Native CI exercises all 23 former routines; static Timeline/Monitoring coverage remains. No change to production migration, ownership, scheduling or schemas. Exact-source CI passed; HA runtime verification pending.

### 0.9.4.3 — Automated end-to-end diagnostics

Owner approved 2026-12-10: fourteen real-installation scenarios exercising temporary Counter creation, HA InfluxDB ingestion, Rename and repeat/return/rapid Rename, deletion decisions, identity restoration and Orphanic scan/Ignore/Clear/invalidation. Explicit administrator run_e2e Action and write confirmation; unique generated aliases, collision checks, exact field-record comparison, actual Worker and verified cleanup through normal deletion decisions. No automatic cleanup after failure or cancellation. Keep audit metadata. No schema or migration-engine changes. Native CI passed and the owner confirmed live E2E 14/14 PASS (see TESTS).

### Journal & Ledger CI extensions (planned)

Extend CI coverage of durable publication, cancellation, failure isolation, detached snapshots, segment revisions, immutable bounds, ownership and exclusive scopes. Do not expose synthetic tests as runtime Actions. Runtime probes must address actual installation-specific state or resources; new probes and exact build scope require owner approval. Worker decision tests await the revised ownership design.

### 0.9.5 — Ownership & Conflict Resolution (staged implementation)

Owner approved the first 0.9.5 build on 2026-12-10: standalone read-only ownership analysis of the complete history of one physical Entity ID, with a standard structured response, CI regressions and an administrator diagnostic Action. No time-filter parameters, no schema changes, no Worker admission or decision changes. Verify this analysis independently before activating the remaining ownership rules in separately approved service builds. The following owner-agreed decision rules from 2026-12-08 remain deferred. See [Developer Guide](docs/DEVELOPER_GUIDE.md#095--ownership-analysis-and-decision-rules).

- Activate read-only Ownership Analysis on Create, Rename and Restore using physical records, effective Ledger claims and monitored Timeline evidence; evaluate relevant gaps, including zero-source and non-overlapping target history.
- At most one active migration Repair per Registry Entry ID. Resolve **Target history exists** before **Unknown source history exists**; other entities continue independently. Reanalyze after each resolution.
- Target resolution: Merge only with proven compatible units and no temporal overlap with Known or Unknown source history; otherwise Archive or Delete. Protect own history (including rename-back) and new live records. Remove Migrator Ignore and arbitrary custom target Rename for this conflict.
- Unknown source decision: Migrate all history or Migrate known history only, regardless of pre-baseline/gap origin. Adopt only with explicit approval.
- Activate whole-segment ownership transfer and explicit Unknown adoption using the new Ledger model. Restore Merge only with the agreed non-overlap, compatibility and ownership safety checks. Retain all other previously agreed decisions, including archive uniqueness and Orphanic Ignore List registration, per-identity issue priority and gap evaluation. Do not introduce segment splitting or joining.

### 0.9.5.1 — Shared HistorySegment model

Owner-approved consolidation of Ledger and standalone Ownership Analysis into one in-memory HistorySegment object. Preserve the existing serialized Ledger and Journal schemas, operation markers and decision behavior. Distinguish the recorded Ledger count from the actual queried count; preserve origin and operation provenance. Normalize the stored Unknown sentinel at the domain boundary. Validate the refactor in CI and real HA before integrating the new decision rules.

### 0.9.5.2 — Ownership analysis consolidation groundwork

Consolidate only untracked Known scopes across verified empty monitoring gaps, without crossing lifecycle boundaries or historical Ledger evidence. Share nanosecond timestamp validation between analysis and Ledger snapshots. Extract legacy migration recovery checks and provide metadata-only registration of a freshly analyzed Known HistorySegment, without enabling it in automatic processing. Remove the obsolete Ledger-only candidate classifier. Preserve existing automatic migration, deletion and Repairs behavior, and all metadata schemas. Batch count queries remain a measured optimization for a later build; the current consolidation adds no queries. Worker/Journal/decision integration requires its own approved build.

### 0.9.5.3 — Ownership interval compatibility

Owner-approved refinement: preserve full Timeline/Monitoring Known intervals and exact stored Ledger bounds, even if samples begin later or end earlier. Do not join across empty monitoring gaps; omit empty scopes. Unknown history with no evidence boundary uses actual first/last record bounds. Bound open Known coverage at the observed snapshot. Compare legacy write-plan Timeline keys as exact nanosecond instants while retaining persisted strings and existing protections. Keep one fully verifying OA; report UTC start/end, elapsed analysis time and logical database read calls. This supersedes 0.9.5.2 gap consolidation. No new decision policy, schema changes or automatic OA admission. Integrate with the existing migration/deletion paths in separately approved work; avoid unnecessary Worker redesign.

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

- **Convertor:** separate HA device/module for historical unit conversion, including numerical value conversion between compatible units. Migrator preserves original measurements; no conversion in 0.9.x.
- **Operation History:** shared Migrator/Orphanic configuration menu view derived from existing Journal and Ledger evidence; no new persistent store. Future Undo actions, including Undo Merge, only where current physical history and retained evidence permit safe separation. No per-record backup or promise of reversibility. See [Developer Guide](docs/DEVELOPER_GUIDE.md#future--operation-history).

## Related documents

- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [Current development checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.3_handover_2026-12-06.md) — 0.9.3 handover and preparation for 0.9.4.
- [0.8.23 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — historical synchronization baseline.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
