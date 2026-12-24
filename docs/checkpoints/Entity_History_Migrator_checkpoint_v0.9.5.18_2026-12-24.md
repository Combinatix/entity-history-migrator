# 0.9.5.18 — Eventor phase 1 handover (2026-12-24)

## Verified baseline

- Repository: Combinatix/entity-history-migrator; working branch: `feature/ownership-0.9.0`.
- Tested source commit: [d0460157](https://github.com/Combinatix/entity-history-migrator/commit/d04601574f82cc486eaafa1ac1477d431cd8b40b), manifest 0.9.5.18. Stable main at `410bd2bd090b0574cdb23f6ef3f9ff14216230e1` was not changed.
- Eventor phase A (three modules): one integration-facing Eventor owns separate Timeline and Journal stores. Lifecycle facts are registered in capture order before requests. Startup reconciliation after Ledger verification recovers missing Journal requests from persisted Timeline facts. Baseline/monitoring observations remain Timeline-only. No schema change from 0.9.5.17.
- Local checks 59/59 PASS; exact-source CI #203 PASS, including packaging. Owner-reported installed E2E All 14/14 PASS, every fixture cleanup verified, lock contention PASS. See [TESTS — ST-047](../../TESTS.md#09518--eventor-phase-1) for limitations. No full independent database, active-write restart or manual Repair UI audit.

## Resume here

1. Read [AGENTS](../../AGENTS.md), [CONTRIBUTING](../../CONTRIBUTING.md), [ROADMAP](../../ROADMAP.md), [Developer Guide](../DEVELOPER_GUIDE.md), TESTS and open Issues. Verify branch, source version and HEAD (this handover is documentation-only).
2. Compare Listener and Eventor with the TO-BE diagram. Phase A is the working baseline, not the final merged Eventor module. Keep Timeline and Journal as independent on-disk files; business decisions do not belong in storage. Eventor may join records by Timeline event ID and coordinate durable storage operations.
3. Design the Manager refactor from current code: processing loop claims eligible requests through Eventor and passes them to Analyze; Analyze reads Eventor, Ledger and database; Logic classifies and selects automatic action, Repair or closure; approved instructions are persisted for the independent Worker. Identify policy remaining in Journal and distinguish it from persistence-level validation and atomic transitions. Preserve chronological registration and the existing protections, settling/retry timing, shared history lock and Worker priority. Do not change ownership policy or lifecycle sequencing in this refactor without separate approval.
4. Review phase B (one public Eventor module, two internal stores) separately, after responsibility boundaries are clear. Propose the next build scope and exact version; wait for owner approval before source changes. The 0.9.x ownership redesign and aggregated Migrator Repairs remain open. Orphanic history deletion, including associated Ledger evidence cleanup, is provisionally deferred to 0.10.x; its final safety/approval design remains open.
5. Keep the existing E2E suite and timing. Further scan optimizations are deferred. Previously identified failed-Delete visibility, crash safety and offline lifecycle cases remain open. Do not assume live tests prove recovery under interruption.

No new implementation, schema, version, merge or release is approved by this handover.
