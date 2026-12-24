# Changelog

Notable changes to Entity History Migrator are recorded here.

## 0.9.5.19 — 2026-12-24 — Eventor A2

- Replace full-store reads in production consumers with scoped history, lookup and count operations. Preserve completed migration evidence for Ledger recovery.
- Expose detached active requests and public types through Eventor. Route offline inspection, backup and reset of Timeline and Journal through its storage interface.
- Keep existing schemas, claim policy, Worker priority and timing. Add query regressions and a production import check.

## 0.9.5.18 — 2026-12-24 — Eventor, phase 1

- Route live and estimated lifecycle registration through Eventor. Load Timeline and Journal together, then reconcile only after Ledger verification.
- Use one runtime interface for Manager, Worker, Repairs, monitoring, sensors and diagnostics. Join current requests by Timeline event ID and reuse counters until either store publishes a new snapshot.
- Preserve storage formats, baseline handling, lock boundaries, approval checks, write priority, retries and recovery rules. Add isolated fault and reload tests for both registration writes.

## 0.9.5.17 — 2026-12-24 — Internal cleanup and indexed diagnostics

- Reuse the ordered Timeline index for restoration and grouping. Derive counts once per published Journal and Timeline snapshot for sensors and the scan gate.
- Share JournalStatus string values, failure handling, deletion marker construction, Ignore List updates, Orphanic device information, connection fields, count queries and diagnostic summaries. Remove the unused Orphanic issue removal wrapper.
- Keep existing schemas, identity strings, decision rules, scan intervals and cancellation handling. No new files.

## 0.9.5.16 — 2026-12-23 — Advanced Reset submission fix

- Fix the unknown step on checked Submit by removing the second confirmation menu. Submit now starts the reviewed backup and reset once. The checkbox wording, reset scope and storage schemas are unchanged.
- Exercise native form and menu creation and check handlers for all returned steps and options.

## 0.9.5.15 — 2026-12-23 — Advanced Reset Repair

- Offer a separate risk acknowledgement and confirmation for identifiable unresolved migrations during an older-schema reset. Include the reviewed identities in the backup manifest.
- Keep exact Ledger scope, stale-review checks, verified backup and hard blocks on unresolved deletions or inconsistent evidence. No storage schema or history processing changes.

## 0.9.5.14 — 2026-12-23 — Registry Listener and Journal refactoring

- Register each persisted Create, Rename, Delete and Restore once through the same Listener-to-Journal interface. Registration preserves prior requests.
- Dispatch requests in the existing Manager loop. Retain Rename settling, retries, Worker priority and shared locking. Guard against stale writes after Delete and same-alias Restore.
- Recover missing requests in Timeline order. Keep explicit deletion approvals separate from lifecycle handling.
- Journal v5 replaces the Rename-only format. Incompatible stores block startup. See README before installation. Ledger format, ownership policy and physical write algorithms are unchanged.

## 0.9.5.13 — 2026-12-15 — E2E recording synchronization

- Wait for complete native InfluxDB field recording before accepting an E2E history snapshot. Observe only allocated Counter state events and derive expected field records from the linked HA writer's event converter; do not assume a fixed number of attributes.
- Retain exact full-snapshot migration, Ledger, ownership and cleanup checks. Capture the complete intermediate alias history in Rapid Rename before admitting its final analysis, while keeping both Registry renames consecutive.
- Preserve the single fourteen-scenario suite, fast polling, ordinary entity timing, Manager, Worker, backend and metadata formats. Release the listener and temporary timing scope on failure/cancellation.
- Add native regression coverage for delayed attributes. Live acceptance and performance measurement remain pending; see ST-042.

## 0.9.5.12 — 2026-12-15 — E2E performance optimization

- Keep one E2E suite, seven selectors and all fourteen independent scenarios, with identical data, Ledger, scope, cleanup and fail-stop assertions.
- During an explicitly invoked E2E run, use 100 ms idle polling and fixture-only inter-job delays; override rename settling only for allocated Registry Entry IDs (1 s, 2 s for Rapid Rename). Preserve ordinary entity settling, retry and inter-job delays. Clear the non-persistent overrides on success, failure and cancellation.
- Poll diagnostic predicates and generated data at 100 ms. Retain the five actual state changes and their 100 ms separation. Retain all full Orphanic scans and report their wait time. Database work and ingestion latency remain environment-dependent.
- No change to production timing outside E2E, ownership, write algorithms, schema or Lock diagnostic. Performance acceptance requires installed timing evidence, not merely CI.

## 0.9.5.11 — 2026-12-15 — Independent Worker refactoring

- Restore the independent Worker background task for approved Archive, conflict Delete, migration and Keep/Delete requests. MigratorManager retains lifecycle handling, analysis and classification. Preserve existing write bodies, approval formats, ownership and recovery rules.
- Retain the shared history lock and write priority; reuse the Journal candidate selection for a read-only analysis admission check. Separate reload-stable loop locks and drain both tasks on unload before removing integration data.
- Preserve the existing metadata writers, schemas, Repair decisions, diagnostics and Orphanic behavior. No new OA, listener workflow, Merge, class rename or schema change. Regression and installation evidence is tracked in TESTS.

## 0.9.5.10 — 2026-12-15 — E2E diagnostics refactoring

- Replace fourteen individual E2E Action selections with seven related test groups plus All. Preserve all fourteen scenarios, independent fixture allocation, verification, cleanup, per-scenario results and fail-stop behavior; All traverses the groups in selector order.
- Keep the existing awaited Action response, shared diagnostic admission, cancellation and TraceLog. No asynchronous result retrieval, new sensors, persistent state or migration/ownership changes. Long grouped runs or All may still time out in the frontend.
- Extend native CI for group membership, selector/schema parity, exact dispatch, summary, fail-stop and cancellation. The former individual selector values are replaced by group values. No metadata reset.

## 0.9.5.9 — 2026-12-14 — Component interface refactoring

- Remove redundant Worker-defined TimelineError; Manager and Worker use the existing OwnershipTimelineError. Preserve permanent analysis failure and write failure handling.
- Separate Manager's engine logger from Worker's; retain TraceLog's existing logger, file format and Registry logger.
- Add shared RepairDecision and WorkerInstruction string enums. Validate the specific allowed subset at Repair/Journal admission and Worker execution; dispatch Keep/Delete History explicitly from Manager and reject mismatched instructions. Preserve conflict decision-to-status mapping, existing persisted string values, approvals, operation IDs, plan and recovery semantics; Merge remains disabled.
- Reject invalid stored deletion decisions on Journal load rather than interpreting them as Keep. No automatic reset or new schema; valid existing metadata remains compatible. Retain all Journal status constants and the existing state machine.
- Extend static and native regression checks. New ownership analysis, E2E frontend timeout handling and Orphanic deletion remain separate. Exact-source CI and installed evidence are tracked in TESTS.

## 0.9.5.8 — 2026-12-14 — Migrator architecture refactoring

- Add MigratorManager for lifecycle responses, existing history analysis, classification, sequential Journal dispatch and deletion decision coordination. Keep the Registry Listener responsible for capture, ordering, Timeline and Monitoring.
- Retain Worker as the executor of persisted approved plans, including existing validation, COPY/DELETE, Ledger evidence and recovery; share claim validation without duplicating algorithms. Keep the same reload-stable locks, ordering, error handling and storage schemas.
- Update architecture and regression references. No new ownership logic, Create/Restore analysis, Merge, Orphanic deletion or reset. Exact-source CI and installed acceptance are tracked separately in TESTS.

## 0.9.5.7 — 2026-12-14 — Single integration version source

- Use `manifest.json` as the sole manually maintained integration version. `const.VERSION` reads the neighboring manifest at import, preserving existing consumers in TraceLog and diagnostics; packaging already uses the manifest. No fallback or second version literal.
- Replace the static duplicate-version comparison with execution of the actual constants module against the repository manifest and two changed temporary manifests. Extend the existing native HA compatibility check to compare the imported version with the manifest and retain the version ordering checks.
- Add the Build Checklist to CONTRIBUTING and update living documentation. No migration, ownership, schema, diagnostics Action or workflow changes; no reset required for compatible metadata.

## 0.9.5.6 — 2026-12-11 — Baseline restoration and stabilization

- Owner-approved restoration of the complete integration source and active regression scripts from the runtime-tested 0.9.4.3 baseline (commit `24324dc`; documentation-only descendant `012da18`), except the new version constants. Preserve the existing Git branch and historical commits. The exploratory 0.9.5–0.9.5.5 monolithic OA approach is discontinued as the active implementation; no replacement OA or new decision policy is introduced.
- Retain the unchanged GitHub Actions workflow, administrator `run_test` lock probe and all fourteen `run_e2e` scenarios. OA-specific Action, shared-model experiments, exact-time and registration changes and dependent OA tests are removed from the active baseline; their source, tests and independent aggregate verification remain available in Git history for future design. This intentionally restores the original 0.9.4.3 timestamp comparison behavior; later nanosecond fixes are candidates for separate review.
- Preserve all serialized schemas (Ledger 2, Journal 4, Timeline/Monitoring/Orphanic 1), identifiers and existing behavior of the restored baseline. No reset, automatic ownership transfer, Merge activation, new physical writes or release is authorized by this source build.
- Consolidate living documentation, link the architecture checkpoint and retain historical records. New OA design starts with caller requirements and responsibility boundaries before implementation. CI and installed baseline acceptance are recorded separately in TESTS.

## 0.9.5.5 — 2026-12-11 — Independent ownership diagnostic verification

- Add two independent full-history field counts for the requested physical alias, before and after the read-only analyze_ownership Action. Use the same backend-supported full timestamp range but no OA segment bounds, Timeline or Ledger filtering. Compare the sum of OA record counts with the final database count and return verification totals, signed difference (OA minus database), status and passed.
- A stable total with a mismatch fails; a changed total is inconclusive and cannot pass. Propagate database read failures. This verifies aggregate counts, not point identity or correctness of ownership classification, and does not provide an atomic snapshot against external writers.
- Keep the OA model, OA timing/read metrics, automatic processing, storage schemas and roadmap unchanged. Add diagnostic comparison and disposable InfluxDB regressions.

## 0.9.5.4 — 2026-12-11 — Ownership analysis compatibility consolidation

- Supersede the exploratory 0.9.5–0.9.5.3 implementation approach where it diverged from the tested 0.9.4.3 history readers. Share the original complete-revision Ledger lookup, retain the established lifecycle interval and backend count mechanisms, and keep the cross-identity physical-history analysis as the additional capability.
- Preserve the HistoryAnalysis and HistorySegment interfaces; add observed measurement_count and interval_closed without changing serialized Ledger or Journal schemas. Retain zero-record effective Ledger snapshots and closed Known scopes, including aliases with no physical data. Empty untracked open/Unknown/Foreign scopes remain omitted; no gap consolidation.
- Reject registration of unclosed observations. Keep existing automatic migration, deletion, recovery and Repairs paths unchanged until the OA compatibility regressions and installed observation are verified. Add comparisons against the actual legacy Worker and Delete reader, plus zero-record, measurement and revision tests.

## 0.9.5.3 — 2026-12-10 — Ownership interval compatibility

- Preserve full proven Timeline/Monitoring boundaries instead of clipping to physical extrema. Keep open Known coverage bounded by the observation horizon. Use physical first/last timestamps only where an evidence boundary is unavailable; omit empty scopes without joining across monitoring gaps.
- Retain exact persisted Ledger boundary strings and original lifecycle boundary text where available. Validate legacy write-plan Timeline keys and interval overlaps as nanosecond instants without relaxing complete-segment identity or recovery checks.
- Add read-only OA diagnostics: UTC started_at/finished_at, monotonic duration_seconds and database_queries (logical backend reads; batching may issue multiple physical requests). No alternative trust-only mode.
- Update native and disposable-backend regressions for legacy boundary compatibility, empty and populated gaps, unbounded Unknown history, exact Ledger strings and diagnostics. Existing automatic processing, decision policy and storage schemas remain unchanged. CI and installed acceptance pending.

## 0.9.5.2 — 2026-12-10 — Ownership analysis consolidation groundwork

- Bridge untracked Known scopes of the same identity across verified empty monitoring gaps. Keep lifecycle boundaries, competing ownership evidence, historical Ledger exclusions and all persisted segment identities/bounds intact. No additional queries for consolidation.
- Share exact nanosecond timestamp parsing/formatting between Ownership Analysis and Ledger snapshot validation. Use numeric nanosecond comparisons for Ledger overlap protection.
- Extract legacy migration recovery checks and add an isolated, metadata-only registration helper for fresh Known HistorySegments. Keep the existing automatic processing path until the separately approved write-plan redesign. Remove the unused Ledger-only candidate classifier.
- Extend isolated/native regressions for nanosecond intervals, empty/nonempty gaps, lifecycle and Ledger boundaries, query counts, registration retries, stale observations and missing recovery evidence. No schema changes; no new automatic write policy. CI and runtime acceptance pending. Batch aggregation is deferred until representative query measurements justify it.

## 0.9.5.1 — 2026-12-10 — Shared history segment model

- Replace the separate in-memory Ledger snapshot and standalone analysis scope with the same `HistorySegment` structure. Ledger resolution returns the common object directly; analysis enriches a detached copy with actual counts, units and reference-relative classification.
- Standardize segment names: physical_entity_id, logical_entity_id, registry_entry_id, start and stop. Preserve UUID, revision, state and Ledger operation provenance. Distinguish ledger_record_count (recorded evidence) from record_count (queried physical count); missing evidence is null. Unknown owner is null in RAM, with the existing storage sentinel unchanged.
- Keep the Action input and outer response keys unchanged. Keep existing serialized Ledger rows, operation markers, Journal gap scopes and all schema versions unchanged; update legacy consumers for the shared model without activating any new decision or migration behavior.
- Extend model, native and disposable InfluxDB regression assertions to verify the shared shape, provenance, observed versus recorded counts and unchanged persisted data. CI and runtime acceptance pending.

## 0.9.5 — 2026-12-10 — Standalone ownership analysis

- Add a read-only analysis of all physical history under one exact Entity ID relative to a stable Registry Entry ID. Return one structured result with non-overlapping Known, Foreign and Unknown scopes, actual field counts, units, and nullable whole-segment UUID, revision and state.
- Resolve complete effective Ledger revisions first; historical physical/original alias evidence prevents stale Timeline fallback. Derive remaining claims across relevant identities using observed monitoring coverage, including open intervals. Overlapping effective Ledger claims remain an ambiguous block; competing Timeline claims remain Unknown. Do not write or materialize segments.
- Add backend exact first/last nanosecond bounds over the supported physical time range; leave existing migration queries unchanged. Add administrator-only `analyze_ownership` Action under Trace logging, with detached lifecycle evidence, shared history lock, settled lifecycle checks and no time filters.
- Extend native CI and disposable InfluxDB regression coverage. No automatic decision logic, migration Worker, Repairs, Orphanic or persistent schema changes. Merge remains disabled; CI and runtime acceptance pending.

## 0.9.4.3 — 2026-12-10 — Automated end-to-end diagnostics

- Add separate administrator run_e2e Action with explicit write confirmation, fourteen live scenarios and fail-stop all mode. Retain the non-destructive run_test Action.
- Generate temporary Counter entities via HA's existing entity component, normal set_value services and Entity Registry lifecycle; use actual Timeline, Journal, Worker, Ledger and Orphanic manager. No persistent Counter Helper collection entry or token required. Counter integration must already be loaded and InfluxDB must record the generated IDs.
- Compare exact field-record multisets including nanosecond timestamps and tags after alias normalization; validate current Ledger state and exact approved deletion scope. Use standard durable deletion decisions for cleanup, retain Timeline/Journal/Ledger audit evidence, preserve failed/cancelled fixtures. Clear Scan scenarios affect the global Orphanic cache, not unrelated data or Ignore entries.
- No migration engine or storage schema changes. CI and live E2E acceptance pending.

## 0.9.4.2 — 2026-12-10 — Diagnostic architecture refactoring

- Move 22 synthetic synchronization, Timeline, Monitoring and Orphanic routines out of the installed component into scripts/diagnostic_routines.py. Preserve their assertions and execute them in pinned-native CI; retain static Timeline/Monitoring coverage.
- Keep the live-instance history lock contention probe in the existing administrator Action. Both test: lock_contention and test: all remain supported; all now reports one runtime check. Former isolated routine names are intentionally no longer accepted by the Action.
- Verify selector parity, CI-only name rejection, diagnostic failure reporting, busy-lock skip, service lifecycle and all 23 former routines in CI.
- Preserve the optional Orphanic Store injection for CI. No production migration, ownership, schema, Worker or monitoring behavior change. CI/package and live installation pending.

## 0.9.4.1 — 2026-12-09 — Orphanic diagnostic tests

- Add eight isolated Orphanic diagnostics to the existing administrator Action; all now runs 23 tests. Cover current-entity exclusion, Ignore List changes and simulated save exceptions, JSON round-trip and storage identity, selective/full Clear, duplicate scans, in-flight invalidation, failed query preservation, and admission/publication blocking.
- Use the real manager and native HA registry helpers with a fixture-local HA facade, synthetic inventory and isolated Store; no production Registry, Repairs, InfluxDB or metadata access. Use event barriers rather than timed races; drain fixture tasks on exit.
- Accept an optional Store in OrphanicManager for isolated testing; default production Store behavior remains unchanged. The intentionally failed synthetic query may emit an expected error log.
- Run the same suite in pinned-native CI and check the Action selector and four-component version ordering. No schema, Worker, ownership, monitoring or UI polling changes. CI and live installation pending.

## 0.9.4 — 2026-12-09 — Segment-based Ledger milestone

- Consolidate the four development builds into the owner-approved 0.9.4 milestone package on the feature branch. Retain the segment-based Ledger, explicit metadata Reset Repair, conflict Repair hotfix and recovery-safety refactoring.
- Include the previously approved 1-second Worker inter-job delay and clarify the Orphanic CLEAR SCAN trace field as `cleared_records`. No additional engine or schema changes.
- Selected dev.4 runtime regressions passed, including repeated Rename, Keep/Restore, Delete, monitoring gaps, separation of owned and unrelated history, and Orphanic cache/Ignore List behavior. See TESTS for exact evidence and limitations.
- Merge stays disabled. Full target-history detection, foreign-target resolution, obsolete partial-write recovery and exact runtime content verification remain open. Clean HA shutdown monitoring and event-driven diagnostic updates are deferred to a subsequent refactoring.
- Journal 4, Ledger 2, Timeline/Monitoring/Orphanic 1 are unchanged from dev.2–dev.4. No reset for valid dev.4 metadata. Exact 0.9.4 CI and runtime installation checks are pending. This is a development milestone, not a public release or main merge.

## 0.9.4-dev.4 — 2026-12-09 — Refactoring and recovery safety

- Reduce the Worker inter-job delay from 10 seconds to 1 second, as approved during dev.4 runtime testing. The configurable migration settling delay and 5-second idle polling interval remain unchanged. This source revision requires separate CI/runtime confirmation from the earlier dev.4 artifact.

- Use one prioritized Worker dispatch for Archive, conflict Delete and Ready migration. Remove unused window/merge helpers and redundant operation wrappers; keep Merge explicitly rejected.
- Pass a single analysis result to Journal; consolidate active-state transitions including Ready supersession. Stage snapshots, publish only after verified HA Store save, drain cancellation, and block further work after an ambiguous save. Journal uses atomic Store writes with actual envelope readback, because HA Store may log write failures without raising.
- Recreate failed Keep Repairs; permit a fresh review after a stale deletion plan only when no prior operation or decision evidence exists. Preserve admitted interrupted plans. Deterministic Ledger recovery blockers fail closed instead of retrying indefinitely. Obsolete partially executed migrations still require manual recovery; do not replay them automatically.
- Share Delete/Keep review UI, conflict confirmation paths, marker construction and connection validation. Batch complete segment-revision queries, reduce repeated owner-ledger reads and strengthen metadata reset pairing by operation identity, rejecting duplicate, contradictory and orphan intent evidence.
- Extend isolated and pinned-native regressions for save failure/cancellation, supersession, argument contracts, failed Keep, stale deletion approval, reset markers and batched lookups. CI and live HA verification pending at source commit.
- No new storage format, ownership policy, Worker or release. Tracked foreign target Archive/Delete remain deliberately blocked until 0.9.5. Exact runtime content verification and full recovery of an obsolete partially executed migration remain open.

## 0.9.4-dev.3 — 2026-12-09 — Conflict Repair hotfix

- Fix local name shadowing of the shared `unit_classes()` function when building the physical quantity label in the history conflict Repair. This resolves the reported HTTP 500 on opening a conflict involving unitless counter history.
- Replace the stale build-specific Merge-disabled note with version-independent wording. The existing Delete, Rename historical data and Ignore menu remains unchanged; Merge stays disabled.
- Add native-dependency regression coverage for empty, fallback, count, known and mixed unit labels and conflict menu initialization.
- No changes to storage schemas, ownership policy, Worker, backend or operation plans; no metadata reset required for an upgrade from dev.2.

## 0.9.4-dev.2 — 2026-12-09 — Metadata schema and Reset Repair

- Use independently required integer schema versions: Timeline 1, Journal 4, Monitoring 1, Orphanic 1, Ledger 2. Use the existing HA Store envelope version and Ledger initialization field; reject newer versions and inspect local envelopes before Store loading.
- Block startup on older incompatible metadata, offering a native Reset Repair with reviewed scope; block reset for missing/ambiguous ownership evidence or unfinished operations. No legacy conversion.
- Back up exact affected local files and annotated CSV of the active Ledger before explicit reset, revalidate the plan and physical Ledger export, remove only affected metadata and reload. Preserve other Ledgers, entity history, HA instance ID and unaffected Orphanic Ignore List.
- Add isolated reset/Repair and actual disposable InfluxDB scoped reset regressions. Runtime acceptance pending; no new migration or ownership decision logic.

## 0.9.4-dev.1 — 2026-12-08 — Segment-based Ledger development candidate

- Introduce immutable segment UUIDs and integer revisions; append complete snapshots and resolve all revisions before filtering by owner or alias. Replace segment `kind` with `segment_state`; retain separate initialization and operation markers. Ledger schema marker 2, Journal schema v4; reject incompatible metadata.
- Persist shared operation UUIDs and segment identities/revisions in the Worker plan. Keep Journal primarily responsible for processing and recovery. Materialize proven segments on demand; untouched Unknown history remains untracked.
- Unify existing Rename, conflict Delete and Archive write paths around whole-segment plans with durable count-verification and deletion-intent markers. Reuse identifiers on recovery; stop ambiguous recovery, block writes intersecting other tracked segments and preserve original approvals. Keep does not change segment state; Delete appends a terminal revision.
- Refuse a repeated destructive write if data remains or reappears after a previous deletion intent, including a committed segment's former alias. Ambiguous pre-delete interruptions require review.
- Disable Merge in Repairs, Journal admission and Worker. New ownership transfer/adoption, conflict policy, gap evaluation, segment splitting/joining and aggregated Repairs remain deferred.
- Add isolated workflow/interrupt tests and disposable InfluxDB content and Ledger-persistence CI regression; package validated source only after CI passes. Runtime HA verification remains pending.
- No legacy conversion or automatic destructive reset. Native Reset Repair remains pending; use a reviewed manual clean start or fresh test environment. This is not a production-ready upgrade.

## 0.9.3 — 2026-12-06 — Ownership Infrastructure

- Name the active Ledger `_ehm_ledger_{ha_instance_id}` using HA's native instance ID. Initialize and verify a dedicated marker before recording lifecycle facts. Refuse missing expected marker with existing local metadata or audit rows with empty local Timeline. No new UUID, old Ledger conversion, automatic deletion or mismatch Repair; explicit manual development cutover is required.
- Introduce entity/time-scoped Known/Unknown/Foreign candidate representation, physical alias Ledger lookup across Registry identities, and conservative effective-location/competing-claim handling. New conflict classification is not enabled.
- Persist relevant unchecked monitoring-gap scopes with stable gap and scope IDs, per-window units and Merge adoption planning evidence in Journal schema v3. No gap database queries, checked transition, ownership transfer or new Repairs yet.
- Remove the explicit two-tag restriction from Flux COPY to use default tag inference. Add isolated tests and an opt-in disposable-bucket content-preservation regression script. Live InfluxDB verification remains pending; production Worker verification stays count-based. No measurement-specific write scopes or numerical unit conversion.
- Existing Orphanic Ignore List, migration policy, deletion decision storage identity and independent scan are retained. The next ownership and Repairs builds remain separate.

## 0.9.2 — 2026-12-06 — Clean-start metadata infrastructure

- Remove temporary Archive Ledger Action following the owner's manual archive and reset. Reject old Timeline fields and Journal schema; verify the active Ledger is empty and no stale monitoring or Journal data exists before a fresh Timeline start. Remove stale Migrator issues only after fresh-start checks. Preserve the existing config entry, Orphanic Ignore List and history.
- Remove redundant Timeline ownership and legacy Rename fields, first-event epoch fallback, pre-monitoring Known exceptions, historical Journal conversions and Ledger bootstrap/replay. Deletion audit markers use the event timestamp without claiming an ownership interval. Require persisted per-window write plans and refuse missing completed Ledger evidence. Retain normal crash recovery and current operation decisions.
- Consolidate Journal write claim routines and derive analysis coverage once; attach monitoring context only to the final detached lifecycle snapshot. Adapt isolated tests to observed monitoring sessions, rejection of old format and missing plans.
- New conflict policy, per-measurement scope, gap processing, transfer and aggregate Repairs are not activated. Remaining infrastructure work is tracked in ROADMAP. Runtime fresh-start/reload/lifecycle verification pending.

## 0.9.2-dev.1 — 2026-12-06 — Temporary Ledger archive transition

- Add administrator-only Archive Ledger Action with read-only preview by default and explicit backup confirmation for writes. Preserve the existing 0.9.1 engine and metadata formats; no automatic reset or refactoring in this transition build.
- Archive the reserved active Ledger measurement to a unique dated name, preserving the existing Ledger's exact integer field, tag set and nanosecond timestamps. Refuse unexpected schemas, destination collisions, active/unresolved work or changed storage identity. Verify full point equality before removal, then verify archive and empty source. Stop new lifecycle admission before removal; disable EHM afterward without restarting this build.
- Only delete the reserved active Ledger measurement within the observed timestamp range. No entity history or Orphanic Ignore List changes. Runtime verification in an isolated bucket remains required.

## 0.9.1 — 2026-12-05 — Monitoring coverage and interval derivation

- Append global monitoring_start/monitoring_stop events to Timeline, separate from entity lifecycle queries. Store the session ID, running state and last_seen in a small independent HA Store; checkpoint every 60 seconds when the lifecycle queue is drained. Clean unload stops at listener detachment; crash recovery uses the matching durable watermark or a later successfully recorded session fact.
- Serialize captured Registry lifecycle notifications in delivery order and reduce the alias cache to Entity ID → Registry Entry ID. Failed capture/persistence processing invalidates coverage, stops accepting new lifecycle work and pauses new Worker jobs until reload. Existing in-flight external operations are not atomic.
- Centralize Known/Unknown interval derivation using monitoring sessions. Preserve already closed historical intervals and leave the open pre-upgrade interval before the first monitored session unproven. Estimated Rename retains both endpoint alias candidates in its final gap. An unchanged alias across reload does not prove continuity. Persist Unknown candidates in rename analysis and log UNKNOWN WINDOW; no Unknown data queries or new Conflict Repairs yet.
- Separate new deletion audit markers from tracked ownership segments; use only derived Known segments for new deletion scope. Preserve existing metadata and exact persisted write scopes; refuse a write plan outside the derived Known set. No history rewrite, storage reset, new conflict decisions or ownership transfers.
- Extend Developer Action to 15 tests, including four monitoring routines using isolated JSON stores; extend static/native validation and record 0.9.0 runtime evidence. Live 0.9.1 verification pending.

## 0.9.0 — 2026-12-05 — Lifecycle tracking

- Record live Create and initial Baseline observations alongside Rename, Delete and Restore in the append-only Timeline. Baselines are batched and apply only to previously unknown active identities; no automatic claim on earlier history.
- Use current Registry API snapshots, not deleted-entry retention or internal HA files. Buffer lifecycle notifications during startup and capture entry snapshots at delivery. Missed transitions use explicitly estimated observation boundaries; do not claim a closed interval with an unknown end. Estimated deletions use a zero-length Ledger audit marker.
- Keep existing persisted facts, rename revisions, Ledger field names, shared synchronization, Repairs and Orphanic behavior. No metadata reset, new conflict algorithm or historical data rewrite. Existing legacy intervals are retained; history before a new baseline remains outside automatic migration until ownership policy is agreed.
- Add five isolated Timeline Developer Action tests (11 total with synchronization), including JSON round-trip and save-failure checks; extend isolated/native CI and enable CI on the ownership branch. Runtime verification pending.

## 0.8.23 — 2026-12-04 — Lifecycle timing

- Trace integration SETUP START/DONE and UNLOAD START/DONE, with monotonic durations; UNLOAD FAILED for an unsuccessful platform unload. Move the session separator from Worker to setup. Preserve independent Worker START/STOP and existing trace options.
- Measure the integration callbacks rather than full HA startup or HA-managed background-task shutdown. No migration behavior, persistent storage, Settings or service changes.
- Record 0.8.22 verification and add isolated unload and static setup trace checks.

## 0.8.22 — 2026-12-04 — Pre-ownership cleanup

- Index Journal startup reconciliation by registry identity in RAM; preserve persisted rows and recovery behavior.
- Read completion evidence once per registry identity during startup. Skip expensive deletion metadata reconstruction only with recorded deletion and completed decision, and no admitted request; retain recovery otherwise.
- Recheck custom archive ID against live Registry and State Machine before archive writes and target deletion. No atomic guarantee against changes during database requests.
- Stop synthetic suite after FAIL/ERROR and mark remaining tests SKIP. Keep current Settings and log behavior.
- Update CI actions to Node 24 versions, add focused isolated/native checks and record 0.8.21 runtime evidence. No ownership revision or Orphanic Delete yet.

## 0.8.21 — 2026-12-04 — Synchronization regression suite

- Extend `run_test` with `all`, lock waiter cancellation, holder cancellation, exception, 200-operation stress and repeated executor cancellation. Run sequentially, report individual outcomes and timings plus aggregate PASS/FAIL/SKIP/ERROR. Keep existing individual contention result and parameters.
- Suppress routine production LOCK ACQUIRED/RELEASED messages without changing locking, operation context or Ledger trace. Retain WAIT, CANCELLED and abnormal releases. Diagnostic tests retain verbose tracing except stress iterations, which are measured in memory and summarized.
- Continue safely after an individual failure; skip tests when the real history lock is busy. No database or persistent-store mutation, new settings, entities or Doctor module. Live migration/recovery tests remain separate.

## 0.8.20 — 2026-12-04 — Runtime lock contention diagnostics

- Add administrator-only Action `entity_history_migrator.run_test` when Trace logging is enabled, with native service description, validated test name and bounded parameters.
- Run synthetic participants against the existing shared history lock; synchronize their attempts, verify exclusion and waiting, return structured PASS/FAIL and emit correlated trace. No history data, storage schema, entity IDs or migration algorithms change.
- Reject parallel diagnostic runs or an already-held history lock; cancel and drain the diagnostic on integration unload. The test does not simulate real COPY/DELETE or guarantee external-writer atomicity.
- Extend isolated synchronization tests and native HA service compatibility checks. Runtime acceptance pending.

## 0.8.19 — 2026-12-04 — History operation synchronization and trace

- Add a shared, reload-stable history lock around each Worker analysis/write/decision and deletion metadata preparation in startup, Registry Listener and Repairs. The existing Worker lifetime lock, Journal/Timeline locks, scheduling priorities and delays remain separate; lifecycle facts and rename revisions do not wait for the history lock.
- Drain executor mutations before releasing the lock on cancellation, including repeated cancellation. Revalidate claimed Worker jobs and loaded Repair/Registry contexts after waiting. Preserve existing storage schemas, ownership rules, migration algorithms and Orphanic scan behavior.
- Trace lock acquisition, contention, release, cancellation and Ledger append/duplicate-skip/error with operation IDs; serialize trace file rotation across executor threads. No new history queue or single-writer refactor.
- Isolated concurrency tests and existing CI checks are required; live HA/InfluxDB regression and recovery tests remain pending.

## 0.8.18 — 2026-12-04 — Compact General settings

- Settings → General shows the inherited connection notice first and the database type, URL, organization, bucket and SSL verification in one native read-only multiline field, followed by the trace checkbox. The frontend renders ConstantSelector labels as plain text with a fixed 24 px margin between fields, so a native multiline text selector is used instead of custom frontend styling.
- Connection values are informational only, contain no credentials, and are not saved as options. An unavailable linked connection is reported explicitly.
- No changes to worker, migrations, restoration, Orphanic navigation, scan behavior, deletion, storage or backend connection handling.

## 0.8.17 — 2026-12-04 — Entity Restoration and shared navigation

- Entity Restoration automatically resolves a previously unapproved Deletion Repair when the same stable registry identity is restored. The exact Delete–Restore pair remains in Timeline; no new persistent schema, deletion decision or history write is introduced by restoration.
- Apply the same rule to startup reconciliation, live restores and late deletion Repair publication. A stale confirmation cannot admit a new approval after restoration; already admitted queued/review/failed decisions and interrupted Ledger decisions remain actionable. Completed decisions remain final. If the Ledger cannot be read, retain the Repair conservatively.
- Trace successful restoration reconciliation. Preserve existing physical ownership boundaries and post-deletion history protection.
- Share domain/prefix navigation, snapshots, Select All, Back, leaf preselection and submission validation in EntitySelectionFlow; keep concrete actions and HA form schemas in their original flows.
- Standardize initial Repair headers: Migrator — Resolve history conflict; Migrator — Resolve deleted entity history; Orphanic — Resolve orphaned entity history. HA supplies the native subtitle.
- Existing Worker, migration algorithms, history queries, persistent storage keys, devices, entity IDs, scan policy and five-second polling remain unchanged.

## 0.8.16 — 2026-12-04 — Module restructuring and shared helpers

- Move Migrator-specific Timeline, Journal, Ledger, ownership, status and Repairs into migrator/; split Orphanic into orphanic/manager.py and orphanic/repairs.py. Keep HA platform entry points and shared Worker in the integration root, with a thin Repairs dispatcher.
- Extract TraceLog into trace.py and preserve original logger names and trace file behavior.
- Use HA split_entity_id, ConfigEntries.async_entries(include_disabled=False) and UNIT_CONVERTERS; share unit_classes and display timestamp formatting in helpers.py. Invalid timestamp display is consistently Unavailable; missing remains an em dash. Native split rejects IDs with an empty domain or object ID.
- Share the per-flow history bounds cache helper without sharing data between flows, and reuse Journal.current_conflicts.
- Retain all entity/device IDs, storage keys/versions, ledger measurement, issue IDs, existing navigation, five-second polling and manual scan policy. No migration algorithm, backend query, or history operation changes.
- Preserve existing isolated tests and add a separate native HA 2026.11.0 compatibility job for units, timestamps, entity IDs, config entry filtering, imports and identifiers. Runtime validation against the user's HA and InfluxDB remains necessary.

## 0.8.15 — 2026-12-04 — Session-local Orphanic inventory and Scope labels

- Keep Orphanic scan records and last successful scan only in RAM. Every HA restart or integration reload starts with an empty inventory, not_scanned status and no Orphanic Repair; only Ignore List and database identity are persisted.
- Ignore legacy stored scan results and remove the legacy cache fields from the matching store on load. The existing Ignore List and storage key/version are preserved; a failed legacy cleanup is logged but does not restore stale results.
- Clear Scan and partial Clear selected no longer write the scan cache to storage. Preserve generation invalidation, shared lock, manual scan policy and existing Migrator scan gate.
- Orphaned entities returns unknown until a valid scan exists, then the actual cached count including zero. Last scan remains unknown when no successful scan exists in this session.
- Use wildcard Scope labels (sensor.*, sensor.esp_*, *) in both Orphanic Repairs and Ignore List; selection logic is unchanged.
- No changes to migration algorithms, history operations, existing unique IDs or source directory layout.

## 0.8.14 — 2026-12-04 — Clear Scan and registry invalidation

- Add Orphanic Clear Scan diagnostic button with an English description excluded from Recorder. It clears all cached records, Last scan, blocked/error status and the aggregated Repair; preserves the Ignore List and does not change database history.
- Migrator invalidates the cache for Entity Registry create, remove and actual Entity ID rename events; ordinary metadata changes do not clear it. Also invalidate after detected startup reconciliation or existing Migrator blocking work. A transient gate prevents scans while a lifecycle event is being recorded.
- Generation token and a shared state lock serialize cache changes and persistence. An in-flight query is allowed to finish; invalidated results and errors are discarded, then Scan status is not_scanned. Repeated scan requests cannot overlap. No automatic new scan is started by Clear Scan.
- If clearing persistent storage fails, stale in-memory findings stay invalidated and the failure is logged/reported; a subsequent clear retries persistence. A restart before a successful save may recover the old persisted snapshot.
- No changes to migration algorithms, persistent schemas, existing unique IDs, backend queries, or directory structure.

## 0.8.13 — 2026-12-04 — Scan feedback and entity help

- Scan status reports blocked when a scan is refused or discarded because of Migrator. The result remains until the next accepted scan request; restart restores the existing persisted last-scan information, not transient blocked/error status.
- Rename Orphanic actions to Add to Ignore List and Delete history of selected entities from DB; shorten both selection dialog descriptions while retaining the field-record count explanation and conditional destructive warning. Delete remains informational only.
- Add English description attributes to all ten entities; exclude description from HA Recorder while retaining the dynamic reason attribute on Blocked by Migrator.
- No changes to migration logic, scan gate criteria, database operations, Settings navigation, or persistent formats.

## 0.8.12 — 2026-12-03 — Diagnostics, scan gate and Settings

- Configure opens Settings or Orphanic — Manage Ignore List. Settings displays backend-supplied read-only connection details; connection editing is not supported.
- Migrator diagnostics: Queued (pending/analyzing/retry/ready/migrating/approved), Completed (retained completed revisions), Skipped (retained ignored/no-source revisions), Failed (current failed revisions). Queued and Failed count current revisions, not time windows. Retired Ready, Conflicts, Approved, Ignored and No source entities are removed from the registry; ordinary deletion handling applies.
- Clear selected until next scan is the first/default Orphanic action; removes only checked active cached IDs, not history or ignored entries.
- Orphanic Blocked by Migrator exposes reason attribute. Manual scans are refused during unfinished, conflict or failed current migrations, open Migrator issues, or queued/review/failed deletion decisions. Gate checked before and after querying. No auto-retry or history deletion added. Failed migrations may require recovery before a scan can run.


## 0.8.11 — 2026-12-03 — Separate devices, unified settings and clear Orphanic issue

- Separate Migrator and Orphanic devices, keeping the original Migrator device identifier and all entity unique IDs.
- Consolidate Configure into General, Migrator and Orphanic sections. Manage Ignore List opens existing navigation without saving other settings edits.
- Add Clear issue until next scan to the Repairs Action dropdown; clear the entire stored scan cache, preserve Ignore List and last scan timestamp, sync the issue and trace the action. Reject clearing during an active scan; restore cache on save failure when no newer result owns it.
- No changes to Migrator algorithms, Worker, backend writes, storage schema or actual Orphanic history deletion.

## 0.8.10 — 2026-12-03 — Module terminology and shared trace

- Prefix Migrator diagnostic names and Repairs titles; standardize Orphanic diagnostic names. Preserve existing entity unique IDs, storage and issue identifiers.
- Add General settings for the existing trace option, keeping Migrator settings and all saved options.
- Share the existing TraceLog instance with Orphanic; prefix EHM, Migrator and Orphanic messages; log scan outcomes and Ignore List changes. Preserve log path and rotation.
- Record user-confirmed 0.8.9 Select All / Ignore List test coverage as partial.
- No migration algorithm, scheduling, file layout, scan blocking or history deletion changes.

## 0.8.9 — 2026-12-03 — Orphanic Select All and record counts

- Add Select All (n) at the root and every grouped level in Repairs and Ignored entities; flatten the current branch, including all domains at root.
- All flat-list IDs start checked; Back returns exactly one visible level. No redundant Select All on checkbox leaves.
- Show last successful scan field-record counts in labels, keeping actual Entity IDs unchanged. Missing cached counts are marked unknown.
- Reject stale menu snapshots and out-of-scope selections; keep existing actions and native Close unchanged.
- Actual deletion, deletion revalidation, verification, logging and coordination remain planned, not implemented.

## 0.8.8 — 2026-11-29 — Orphanic warning and final dialog polish

- Replace the disabled text field with the user-tested native ConstantSelector, conditionally displayed for Delete selected.
- Warning: "⚠️ All historical data for the selected entities will be permanently deleted."
- Delete placeholder ends the flow with the standard HA Close button, like the existing Ignore and Remove completion notices. No final Back or Domains menus.
- Keep navigation, direct Submit, older-HA warning fallback, scan logic and database behavior unchanged.
- Update isolated flow tests and translations. Actual Delete remains unimplemented.

## 0.8.7 — 2026-11-29 — Direct Orphanic actions

- Ignore selected and Remove from Ignore List apply immediately on Submit; remove the extra confirmation steps.
- Add a conditional read-only destructive-operation warning beneath Action on HA 2026.11+; older versions show the warning in the Delete option itself.
- Delete remains informational only; no historical data changes. Back and prefix navigation are unchanged.
- Record Action dropdown → Back as a future Migrator UI improvement.
- Update isolated flow tests to cover immediate actions, stale selections, and both warning schema paths.

## 0.8.6 — 2026-11-29 — Live entity detection and shared Ignore List navigation

- Compare database history with the union of the current Entity Registry and live State Machine, including unregistered entities such as sun.sun.
- Initially check all leaf Entity IDs; preserve the exact edited selection on review Back and validation errors.
- Add Delete selected as an informational-only action, with no database or Ignore List modification.
- Reuse EntityPrefixNavigator in Configure → Orphanic — Ignored entities, with domain/prefix navigation, Back, checked leaves and explicit Remove confirmation.
- Request a scan through the existing unignore operation after confirmation. Migration engine and database write behavior unchanged.
- Add isolated flow and live entity set tests; HA runtime tests pending.

## 0.8.5 — 2026-11-29 — Recursive Orphanic prefix navigation (feature branch)

- Replace group checkboxes with native recursive prefix menus, with Individual entities only at mixed levels.
- Skip redundant single-group levels; show unchecked individual IDs directly at leaves.
- Back on menus and through the leaf Action selector returns one visible level. Back from review retains checked IDs.
- Introduce reusable database- and HA-independent entity_navigation module; keep Ignore List settings unchanged until Repairs is validated.
- Add isolated navigation and actual flow-class tests, including stale selections and exact coverage of leaf IDs.
- No migration, inventory backend, or historical-data write changes. HA runtime validation remains pending.

## 0.8.4 — 2026-11-29 — Prefix-grouped Orphanic selection (feature branch)

- Added disjoint checkbox groups for two or more Entity IDs sharing complete underscore-delimited prefixes, followed by individual ungrouped IDs.
- No rows selected initially; no artificial Other group. Action remains below the list.
- Restored Submit → Confirm / ← Back / ← Domains; the review lists exact expanded Entity IDs. Only Confirm updates the Ignore List.
- Preserved selections on Back when group membership is unchanged; stale selections cannot silently add IDs.
- No changes to the inventory backend, migration engine or historical data operations. Runtime UI verification remains pending.

## 0.8.3 — 2026-11-29 — Checkbox-list Orphanic selection (feature branch)

- Replaced the cumbersome dropdown multi-select with a visible Home Assistant LIST-mode multi-select, with all orphaned Entity IDs checked initially.
- Placed the **Action** selector after the entity list; only **Ignore selected** is offered until safe deletion is implemented.
- **Submit** now immediately adds the selected IDs to the Orphanic Ignore List, without the confusing extra confirmation dialog. The action is reversible through Configure.
- Kept the compact domain-grouped primary Repairs menu and the database-neutral backend scan unchanged.
- Updated translations and static validation. Checkbox rendering and default selection still require a Home Assistant UI test.

## 0.8.2 — 2026-11-29 — Domain-grouped Orphanic Repairs (feature branch)

- Replaced the original 20-record listing on Orphanic's primary Repairs screen with one menu entry per orphaned entity domain, showing its count in descending order.
- Added a secondary domain-scoped, searchable multi-select of orphaned Entity IDs.
- Added a Migrator-style tertiary confirmation menu with **Confirm**, **← Back** (preserves the selection), and **← Domains** (returns to the primary menu).
- Ignore List updates happen only after **Confirm**. Existing read-only scan results, database backend isolation, and the migration Worker are unchanged.
- Added static checks for dynamic domain options, confirmation navigation and translation consistency; Home Assistant runtime UI validation is pending.

## 0.8.1 — 2026-11-29 — Orphanic test build (feature branch)

- Fixed the initial Orphanic scan failure from InfluxDB Flux `unsupported aggregate column type time`: record counts now aggregate numeric values instead of the `_time` column.
- Routed the full physical-entity inventory through the existing `HistoryBackend` abstraction; the optimized single-query Flux implementation now lives only in `backends/influxdb_flux.py`.
- Orphanic now reuses the backend's storage identity and has no direct database client or query-language dependency.
- Preserved independent Orphanic ignore state and the existing migration Worker, Timeline, Journal and Ledger behavior.
- Static GitHub Actions checks are available; the revised inventory query still requires live InfluxDB/HA verification before release.

## 0.8.0 — Orphanic preview (feature branch)

- Added isolated Orphanic read-only inventory of InfluxDB physical entity IDs compared with current HA Entity Registry.
- Added a manual Orphanic Scan button and three diagnostic sensors on a Home Assistant device.
- Added one aggregated Orphan Detection Repairs issue with Recheck again and Ignore selected.
- Added a persistent, storage-target-scoped Ignore List and management through Options → Orphanic — Ignored entities.
- No automatic deletion, migration write, bulk delete, or periodic scanning. Existing migration Worker, Timeline, Journal and Ledger algorithms are unchanged.
- Initial Home Assistant startup and entity registration were observed working, but the first live Orphanic scan failed on a Flux time-column aggregation. Follow-up correction is part of 0.8.1.

## 0.7.13 — 2026-11-08

- Unified all Repairs date/time displays in the Home Assistant configured local timezone.
- First seen / Last seen and deletion ownership range start / stop now share one formatter.
- Display format: `YYYY-MM-DD HH:MM:SS TZ`; fractional seconds are omitted.
- Invalid timestamps display `Unavailable` instead of raw ISO values.
- Internal timestamps and machine-readable logs remain UTC.

## 0.7.12 — 2026-11-08

- Shortened all Repairs confirmation descriptions: Merge, Delete, Ignore, Archive, deleted-entity Delete and Keep.
- Shortened the Rename historical data form description while retaining archive verification and Archive Entity ID validation requirements.
- Preserved measurement counts, backend record counts, units, relevant Entity IDs, proven interval scope and destructive warnings.
- Fixed the custom archive confirmation Back action to return to the Archive Entity ID form using the existing `back_to_custom` translation and handler.
- Removed unused Repairs translation placeholders.
- Audited Repairs translation keys; retained dynamically selected `deletion_review` and `deletion_failed` steps.
- No migration engine or database-write behavior changed.

## 0.7.11 — 2026-11-08

- Standardized Repairs terminology around `Old Entity ID`, `New Entity ID`, `Old Entity History`, `New Entity History`, `Archive Entity ID`, `Archive Entity History` and `Deleted Entity ID`.
- Removed repeated Source / Target database history blocks from the Rename historical data form.
- No migration engine or database-write behavior changed.

## 0.7.10 — 2026-11-08

- Fixed literal newline escapes in the main conflict Repair description.
- Clarified the destructive Confirm delete warning.
- Used `Not identified` for an unidentified physical quantity and `No unit` only when no unit is configured.
- No migration engine or database-write behavior changed.

- Correct the InfluxDB 2 DELETE upper bound to preserve half-open segment semantics; include exact nanosecond boundary regression coverage. The earlier real-database DELETE failure blocks the package until the corrected fixture passes.
