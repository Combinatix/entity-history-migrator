# Roadmap

**Current source:** 0.9.5.17 (internal cleanup and indexed diagnostics, unreleased)
**Last stable packaged baseline:** 0.7.13  
**Updated:** 2026-12-24

Milestone scope and status. Approval rules: [CONTRIBUTING](CONTRIBUTING.md).

| Version | Scope | Status |
|---|---|---|
| 0.8.x | Migrator, read-only Orphanic, shared history lock and diagnostics | Baseline accepted. Full safety validation remains open. |
| 0.9.x | History ownership and aggregated Migrator Repairs | 0.9.5.17 CI #201 passed. Installed acceptance pending (ST-046). Ownership redesign pending. |
| 0.10.x | Orphanic history deletion using the shared Worker | Provisionally planned after 0.9.x |
| 1.0.0 | First stable public release with both modules, including Orphanic Deletion | Pending both milestones and release validation |
| 1.x | Maintenance and incremental improvements | Future |
| 2.0.0 | Reference Inspector as a separate module and HA Device | Future |

## 0.9.x — History ownership

- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2): detect foreign or unknown history on Create, Rename and Restore, including non-overlapping and target-only history. Proven same-identity history may migrate automatically only when safe.
- [Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3): aggregate Migrator Repairs by problem type with individual and bulk resolution in the native HA UI.
- [Issue #4](https://github.com/Combinatix/entity-history-migrator/issues/4): Ledger terminology change deferred. Version and compatibility design require approval.
- Retain the database-only Ledger and shared history lock. Verify crash recovery, offline Delete/Restore and database safety, including controlled interruption during writes. Orphanic remains read-only.

### Development milestones

See [CHANGELOG](CHANGELOG.md) for build details and [TESTS](TESTS.md) for CI and installed evidence. The latest [audit checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.13_2026-12-16.md) records remaining risks.

| Version | Milestone |
|---|---|
| 0.9.0–0.9.1 | Persistent lifecycle tracking, monitoring coverage and Known/Unknown interval partitioning. |
| 0.9.2–0.9.3 | One-time development clean start, instance-specific Ledger and monitoring gap candidates. Do not repeat the cutover during routine upgrades. |
| 0.9.4 | [Segment-based Ledger](docs/DEVELOPER_GUIDE.md#094--ledger-ownership-transfer), durable plans and recovery safeguards. Keep the foreign-target guard (EH-072) until Issue #2 is resolved. See the [source review](docs/REVIEW_0.9.4-dev.3_2026-12-09.md). |
| 0.9.4.1–0.9.4.3 | Separated synthetic CI diagnostics from installed probes and established the fourteen-scenario E2E baseline. |
| 0.9.5–0.9.5.5 | Discontinued the monolithic Ownership Analysis (OA) experiment. See the [architecture checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md). |
| 0.9.5.6–0.9.5.7 | Restored the tested 0.9.4.3 baseline and made the manifest the single version source (ST-035–036). |
| 0.9.5.8–0.9.5.9 | Separated lifecycle detection, Manager coordination and execution. Introduced shared decision and instruction enums without changing stored Journal values (ST-037–038). |
| 0.9.5.10 | Split installed E2E diagnostics into seven selectable groups with independent fixtures. Long runs, including All, may still time out (ST-039). |
| 0.9.5.11 | Restored the [independent Worker](docs/DEVELOPER_GUIDE.md#migrator-manager-and-worker), preserving write priority, shared locking and recovery (ST-040). |
| 0.9.5.12–0.9.5.13 | Shortened fixture waits and synchronized native field recording after a Rename Back failure. Production timing and schemas stayed unchanged (ST-041–042). |
| 0.9.5.14 | Unified lifecycle registration and restart recovery in Journal v5. Existing Manager loop and independent Worker retained. |
| 0.9.5.15 | Review and explicitly abandon identifiable unresolved migrations in the native metadata Reset Repair. |
| 0.9.5.16 | Submit the acknowledged Advanced Reset directly without an intermediate menu. |
| 0.9.5.17 | Reuse Timeline indexes, share status projections and consolidate repeated code. |

**E2E audit (2026-12-16).** All seven groups passed with 16 verified fixture cleanups. Runtime fell from 473.306 s to 347.603 s (26.6% reduction), short of the 118.327 s target. Full Orphanic scans and asynchronous native recording dominate. Keep one suite with full verification. Further scan optimization and frontend timeout redesign are deferred. Any inventory query change requires equivalent counts and time bounds.

**Audit follow-up (ST-045).** Review visibility of failed Delete metadata work with Repairs disabled. Profile initial Manager wake-up and reset stages before changing timing.

**Deferred diagnostics.** Retain the 60-second heartbeat pending event-driven diagnostic updates and clean shutdown monitoring changes. Orphanic rename and deletion groups remain unimplemented.

### Journal & Ledger CI extensions (planned)

Extend CI coverage of durable publication, cancellation, failure isolation, detached snapshots, segment revisions, immutable bounds, ownership and exclusive scopes. Worker decision tests await the revised ownership design. Follow the [CI and installed diagnostics policy](CONTRIBUTING.md#ci-versus-installed-diagnostics).

### 0.9.5 — Ownership & Conflict Resolution (staged implementation)

Handle ownership on Create, Rename and Restore. Resolve target conflicts before Unknown source decisions. Plan whole-segment adoption, Archive/Delete and conditional Merge under the [ownership rules](docs/DEVELOPER_GUIDE.md#095--ownership-analysis-and-decision-rules). Merge remains disabled.

### Next ownership design (version not yet approved)

Design the replacement OA from actual callers. See [ownership analysis design](docs/DEVELOPER_GUIDE.md#ownership-analysis-design--open) for the agreed boundaries and open interface decisions. Review exact timestamp comparison improvements separately. Obtain approval of the concrete design, scope and version before any implementation.

#### Migrator workflow review — current and target (2026-12-23)

**AS-IS — Rename workflow (0.9.5.14)**

```mermaid
flowchart TD
    E["Registry Event"] --> L["Registry Listener"]
    L --> T["Timeline"]
    L -->|After Timeline save| JP["Journal: pending"]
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

The Listener registers all four event types in Journal after Timeline persistence. The Manager polls for eligible requests. Rename still saves analysis and classification together. Splitting those stages and changing ownership policy remain future work.

| Lifecycle event | Current Manager processing |
|---|---|
| Create | Acknowledge the event without history analysis. |
| Rename | Observe the settling delay, analyze, classify and synchronize conflict Repairs. |
| Delete | Reconcile ownership metadata and optionally open a Keep/Delete Repair. Only an explicit approval can queue a deletion decision for the Worker. |
| Restore | Check whether the prior deletion Repair can close. |

**TO-BE — simplified target workflow (design draft)**

```mermaid
flowchart TD
    subgraph BG[" "]
        RE[Registry Event]

        subgraph RL[Registry Listener]
            EC[Event Capture]
            ER[Event Registration]
            EC --> ER
        end

        subgraph M[Manager]
            PL[Processing Loop]
            A[Analyze]
            L[Logic]
            AP[Automatic Process]
            RD[Repair / Decision]

            PL --> A
            A --> L
            L -->|Automatic| AP
            L -->|User decision| RD
        end

        RE --> EC
        EC -. Write event .-> TL[Timeline]
        ER -. Create pending request .-> J[Journal]
        J -. Poll pending requests .-> PL
        TL -. Read history .-> A
        A -. Write analysis results .-> J
        J -. Read analysis results .-> L
        L -. No action required .-> J
        AP -. Write approved instructions .-> J
        RD -. Write approved instructions .-> J
        J -. Read approved instructions .-> W[Worker]
        W -. Write execution results .-> J
    end

    style BG fill:#b8b8b8,stroke:#888888,stroke-width:1px
    style RL fill:#fff0d6,stroke:#ad7924,stroke-width:2px,color:#49320e
    style M fill:#eaf2fc,stroke:#37689c,stroke-width:2px,color:#172b45
    style TL fill:#111111,color:#ffffff,stroke:#000000
    style J fill:#111111,color:#ffffff,stroke:#000000
    style W fill:#e1f3df,stroke:#487d42,stroke-width:2px,color:#172b17
    linkStyle default stroke:#202020,stroke-width:2.5px,color:#111111
```

Solid arrows show control flow. Dashed arrows show reads and writes. **Timeline records what happened. Journal tracks how each event is processed.** The Listener, Manager and Worker pass work through Journal without calling one another directly.

1. **Event Capture.** The Registry Listener captures Entity Registry changes in order, identifies Create, Rename, Delete or Restore, and saves the event in Timeline. It also invalidates cached Orphanic scan results.
2. **Event Registration.** Once the Timeline write succeeds, the Listener creates one `pending` request in Journal for the Migrator module, linked by `timeline_event_id`. This completes the handoff to the Manager.
3. **Processing Loop.** The Manager polls Journal and claims eligible requests. The existing loop handles the Rename settling delay and analysis retries without additional timers or background tasks.
4. **Analyze.** The Manager reads the event and its history from Timeline, compares Ledger evidence with the actual database records and saves its findings in the same Journal entry.
5. **Logic.** The Manager evaluates the saved findings and chooses automatic processing, a user decision or **no action required**. If there is no history to migrate and no conflict to resolve, for example, it closes the request in Journal without involving the Worker.
6. **Automatic Process / Repair Decision.** Both paths save approved instructions in Journal. If a user decision requires further analysis or planning, the Manager completes that work before authorizing execution. Its role ends once the instructions are saved.
7. **Worker.** The independent Worker claims approved instructions from Journal, executes the operation, verifies the result, updates the Ledger and records the outcome in Journal.

**Startup recovery (implemented in 0.9.5.14).** Registration and Timeline persistence remain separate writes. At setup, `ProcessingJournal.async_reconcile()` restores missing requests in Timeline order for all four event types. Startup reconciliation handles existing deletions and restorations before buffered events are released. See [Journal](docs/DEVELOPER_GUIDE.md#journal) for recovery boundaries.

**Open design work**

- Map lifecycle handling, analysis and decisions to existing functions. Define how to resume interrupted stages, revalidate stale approvals and block unsafe operations.
- Preserve segment identities and revisions, operation IDs, recovery evidence and the shared history lock. Review Ledger write responsibilities separately. This draft introduces neither a per-segment lock nor an exclusive Ledger writer.

### 0.9.6 — Aggregated Migrator Repairs (provisional)

Support individual and bulk decisions in one native Repair per problem type. Preserve each entity's scope and decision, with one active problem per Registry Entry ID. Keep the existing Orphanic scan gate. Archive registration in the Orphanic Ignore List belongs to 0.9.5. Complete 0.9.x regression testing before release.

Technical requirements and open implementation decisions: [Developer Guide](docs/DEVELOPER_GUIDE.md#planned-architecture-changes).

## 0.10.x — Orphanic Deletion (provisional)

- Implement actual deletion of explicitly selected orphaned Entity IDs through the shared Worker, with Migrator priority and global gate. Scan remains an independent read-only task.
- Review the earlier [Orphanic deletion design](docs/DEVELOPER_GUIDE.md#010x--orphanic-deletion) against the revised Ledger. Queue persistence, pause/abort, recovery and exact approval semantics remain open.
- Validate destructive operations in an isolated bucket before release.

## 1.0.0 — First stable public release

Requires verified 0.9.x and 0.10.x, installation/upgrade/safety documentation, supported HA version, packaging checks, test register and known limitations. Follow the release approval rules in [CONTRIBUTING](CONTRIBUTING.md#5-version-and-release-housekeeping).

## 1.x — Maintenance

Bug fixes, optimization and incremental improvements. Doctor (failure diagnostics, health checks) and additional Developer Action tests are deferred and do not block Orphanic Deletion. No new Settings or logger levels planned. Schedule issues only after agreement.

## 2.0.0 — Reference Inspector

Separate module and HA device to detect broken Entity ID references after lifecycle changes. Read-only discovery. Explicit approval for repairs. No blanket configuration rewrite. The detailed design remains open and does not block 1.0.0.

## Future modules and capabilities (unscheduled)

- **Monitoring-gap optimization:** review safe reduction of unnecessary fragmentation across empty restart gaps without weakening evidence, immutable segment boundaries or write safety. No scheduled version.
- **Convertor:** separate HA device/module for historical unit conversion, including numerical value conversion between compatible units. Migrator preserves original measurements. No conversion in 0.9.x.
- **Operation History:** shared Migrator/Orphanic configuration menu view derived from existing Journal and Ledger evidence. No new persistent store. Future Undo actions, including Undo Merge, only where current physical history and retained evidence permit safe separation. No per-record backup or promise of reversibility. See [Developer Guide](docs/DEVELOPER_GUIDE.md#future--operation-history).

## Related documents

- [Historical development checkpoint — 0.9.5.9](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.9_2026-12-14.md) — source audit, verified CI and installed evidence, limitations and next steps.
- [Developer Guide](docs/DEVELOPER_GUIDE.md)
- [0.9.3 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.3_handover_2026-12-06.md) — historical handover and preparation for 0.9.4.
- [0.8.23 handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — historical synchronization baseline.
- [0.8.22 cleanup checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) — historical pre-timing candidate.
- [Ownership revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — baseline, open design questions and test matrix.
- [Previous checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — historical 0.8.18 baseline and original Orphanic Deletion design, now deferred to 0.10.x.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — individual bugs, ideas, enhancements and questions.
- [CONTRIBUTING.md](CONTRIBUTING.md) — project management and change approval rules.
