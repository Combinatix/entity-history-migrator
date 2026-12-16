# Roadmap

**Current source:** 0.9.5.13 (E2E recording synchronization, not released)  
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-15

Milestone scope and status. Approval rules: [CONTRIBUTING](CONTRIBUTING.md).

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator and read-only Orphanic; history operation synchronization and diagnostics | Baseline accepted; end-to-end safety tests pending |
| 0.9.x | History ownership revision, [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), and aggregated Migrator Repairs, [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3) | 0.9.5.6 verified development baseline; 0.9.5.8 CI and live E2E 14/14 passed; 0.9.5.9 CI and five selected installed E2E scenarios passed; 0.9.5.10 CI and seven installed groups (14/14 scenarios) passed; new OA design pending |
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

### 0.9.5.10 — E2E diagnostics refactoring

Owner-approved 2026-12-15: seven selectable groups cover all fourteen existing scenarios plus All. See [Developer Guide](docs/DEVELOPER_GUIDE.md#live-end-to-end-diagnostics) and ST-039 in TESTS. Preserve the awaited Action response and existing safety, fail-stop, cleanup and cancellation behavior. Keep independent fixtures within each group rather than risk shared lifecycle state or reduced coverage. No new diagnostic sensor, persistence or asynchronous result retrieval. Exact-source CI/package and all seven installed groups passed (14/14 scenarios, verified cleanup; ST-039). No frontend timeout reported for grouped calls. All was not separately invoked on the installed instance.

The owner deferred frontend timeout redesign because separate group invocations should shorten runs; this supersedes the earlier background-task proposal. Long groups and All may still time out. Revisit only if the grouped runtime evidence warrants it. Orphanic rename/deletion groups are not implemented. New OA remains a separate approved scope.

### 0.9.5.11 — Independent Worker refactoring

Owner-approved isolated service build: restore the independent Worker task, move approved deletion dispatch and outcome handling with it, retain Manager analysis and classification. Preserve Worker priority, existing shared history lock and whole-plan approval/recovery; maintain write-before-analysis admission for already eligible operations using the Journal's existing candidate predicate. Separate task lifetime locks and explicitly cancel/drain both tasks on unload. No new per-segment lock, sole Ledger writer, listener refactor, class rename, ownership policy or schema change. CI and installed acceptance: ST-040 in TESTS. The diagrams below remain the dated 0.9.5.10 architectural review, not a claim that the full target is implemented.

### 0.9.5.12 — E2E performance optimization

Owner-approved single E2E suite; target at most one quarter of the previous approximately 473 s full-suite duration on comparable resources. Shorten fixture timing and diagnostic polling without dropping scenarios or verification; retain full Orphanic scans, measure scan latency separately. No second E2E mode, no production configuration change, no schema change or ownership refactoring. See ST-041 for CI and installed performance evidence. Installed acceptance of the independent Worker remains open.

### 0.9.5.13 — E2E recording synchronization

Owner-approved diagnostic-only correction after the installed 0.9.5.12 Rename Back test failed before its third rename. Wait for all field records produced by observed native fixture events; keep strict content and cleanup checks and existing fast polling. No change to production engine or schemas. Verify installed Rename group first, then all fourteen scenarios and elapsed times. See ST-041 and ST-042.

**Audit 2026-12-16:** CI PASS, all fourteen installed E2E scenarios PASS in seven groups; 16 cleanups verified. 347.603 s total (26.6% improvement), versus the target <=118.327 s. Full scans and asynchronous native recording dominate; polling is no longer the meaningful bottleneck. Retain one suite and all verification. Further full-inventory query profiling/optimization is a proposal only, subject to owner approval and exact count/bounds equivalence tests; no new build is approved by this audit. Preserve the existing Manager/ownership roadmap. See [audit checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.13_2026-12-16.md) and ST-042 for findings and unverified cases.

### Next ownership design (version not yet approved)

Design the replacement OA from actual callers; see [ownership analysis design](docs/DEVELOPER_GUIDE.md#ownership-analysis-design--open) for the agreed boundaries and open interface decisions. Review exact timestamp comparison improvements separately. Obtain approval of the concrete design, scope and version before any implementation.

#### Migrator workflow review — current and target (2026-12-15)

Next session priority: compare the actual 0.9.5.10 workflow with the simplified target before planning any source changes. The diagrams deliberately omit Orphanic, Worker internals, monitoring, startup reconciliation and crash recovery; they describe the principal lifecycle-to-approval path, not a complete component dependency graph. Multiple Journal boxes represent stages in the same persistent store, not separate stores.

**AS-IS — current Rename workflow (0.9.5.10)**

```mermaid
flowchart TD
    E["Registry Event"] --> L["Registry Listener"]
    L --> T["Timeline"]
    T --> EA["Event Analysis"]
    EA --> JP["Journal: pending"]
    JP --> HA["History Analysis"]
    HA --> LG["Logic / Classification"]
    LG --> JA["Journal: analysis result + status"]
    JA -->|ready| R["Ready"]
    JA -->|no_source| N["No source — finished"]
    JA -->|conflict| P["Repair / Decision"]
    P --> JD["Journal: resolution"]
    classDef store fill:#e8f1ff,stroke:#3b82f6,color:#172554
    class T,JP,JA,JD store
```

This is a logical workflow: the Registry Listener durably records the Timeline event and then calls Manager, rather than Timeline emitting a notification. Event handling, polling, History Analysis and classification are currently in `migrator/manager.py`. Manager persists the analysis result together with its classified status. Repairs records the user's resolution directly in Journal. The current conflict path does not generally reanalyze after resolving a conflict.

| Lifecycle event | Current processing |
|---|---|
| Create | Timeline only. |
| Rename | Register pending Journal revision, claim and analyze, classify, persist result and synchronize conflict Repair. |
| Delete | Supersede active rename work, reconcile deletion ownership metadata in Ledger and optionally create a Keep/Delete Repair. Approved deletion requests are persisted separately in Journal. |
| Restore | Evaluate whether the preceding Deletion Repair can be closed; no new general history-analysis job. |

**TO-BE — simplified target workflow (design draft)**

```mermaid
flowchart TD
    E["Registry Event"] --> L["Registry Listener"]
    L --> T["Timeline"]
    T --> A["Analyze"]
    A --> J["Journal: analysis results"]
    J --> G["Logic"]
    G -->|Automatic| AP["Automatic Process"]
    G -->|User decision| P["Repair / Decision"]
    AP --> I["Journal: approved instructions"]
    P --> I
    I --> W["Worker"]
    classDef store fill:#e8f1ff,stroke:#3b82f6,color:#172554
    class T,J,I store
```

The target diagram records the agreed conceptual flow. In the latest discussion the owner also agreed that the Registry Listener should register a durable pending analysis request in Journal after Timeline persistence, rather than introducing a separate Event Analysis stage solely for that registration. Analyze will consume that request; the pending stage is implicit in the simplified diagram above. No claim is made that Timeline itself dispatches an event. Logic evaluates persisted analysis findings and selects an automatic operation, a Repair or a terminal no-work outcome. Preserve the direct Repairs-to-Journal path for decisions that fully authorize the reviewed operation; decisions requiring additional analysis or planning must return to the appropriate processing stage.

**Review agenda for the next session**

- Map existing functions and actual data/event paths before moving code. Separate lifecycle admission, History Analysis and decision logic; aim for a common workflow without duplicating algorithms.
- Preserve the existing Rename recovery mechanism (`ProcessingJournal.async_reconcile()`): reconstruct missing Journal rows from Timeline, mark obsolete revisions superseded and recover interrupted analysis. Extend reconciliation for any newly admitted lifecycle event types; do not assume two Store writes are atomic.
- Define the durable analysis-result and approval boundaries, stale-scope revalidation and blocking conditions. Preserve existing segment identity/revision, operation IDs, recovery evidence and shared history synchronization. No additional per-segment lock is approved.
- Review the previously discussed independent Worker processing loop and Ledger write responsibilities separately. Current Manager/Repairs/initialization paths also initiate Ledger writes; neither a sole-writer refactor nor new Worker behavior is included in this documentation change.
- Complete and approve the component/workflow design, exact implementation scope and version before modifying source. No source changes, schema changes or build are authorized by this roadmap entry.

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

- [Current development checkpoint — 0.9.5.13](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.13_2026-12-16.md) — E2E optimization rationale, exact-source CI and installed audit, remaining performance and safety limitations.
- [Historical development checkpoint — 0.9.5.9](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.9_2026-12-14.md) — source audit, verified CI and installed evidence, limitations and next steps.
- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [Historical handover — ownership architecture review](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) — reasons for the abandoned implementation, verified 0.9.5.5 evidence and design questions; the 0.9.5.6 restoration above supersedes its previously open baseline decision.
- [0.9.3 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.3_handover_2026-12-06.md) — historical handover and preparation for 0.9.4.
- [0.8.23 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — historical synchronization baseline.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
