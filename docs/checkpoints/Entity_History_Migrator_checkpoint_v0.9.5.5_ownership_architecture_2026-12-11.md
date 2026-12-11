# Entity History Migrator — checkpoint: 0.9.5.5 ownership architecture review

**Date:** 2026-12-11  
**Repository:** Combinatix/entity-history-migrator  
**Working branch:** feature/ownership-0.9.0  
**Integration version:** 0.9.5.5 (unreleased test candidate)  
**Status:** Development paused for architecture review; the current monolithic OA approach is probably a dead end as the production interface, not a failed test or a decision to discard the entire feature branch.

This checkpoint records the final discussion, observed results and unresolved design questions before a new chat. It is not approval for another build, source change, rollback, schema change, reset, merge or release. Read [CONTRIBUTING](../../CONTRIBUTING.md), [Developer Guide](../DEVELOPER_GUIDE.md) and [ROADMAP](../../ROADMAP.md) before resuming. Do not rely on a chat summary as the design authority.

## Verified baseline

| Item | Value |
|---|---|
| Source commit immediately before checkpoint | [2b7bda0330362d5b66b68bcc058d7a034e37edb9](https://github.com/Combinatix/entity-history-migrator/commit/2b7bda0330362d5b66b68bcc058d7a034e37edb9) |
| Manifest version | 0.9.5.5 |
| Exact-source CI | [#174 / 48674500576](https://github.com/Combinatix/entity-history-migrator/actions/runs/48674500576), completed successfully: validate, native-ha-compatibility and package |
| Build artifact | [entity-history-migrator-0.9.5.5](https://github.com/Combinatix/entity-history-migrator/actions/runs/48674500576/artifacts/16469555922), not expired at verification |
| Last live full E2E baseline before OA | [0.9.4.3 / 012da18a8a96f474a17f131d4c2d53bf736f35c5](https://github.com/Combinatix/entity-history-migrator/commit/012da18a8a96f474a17f131d4c2d53bf736f35c5), documented 14/14 live E2E scenarios passed; see TESTS for limitations |
| Stable main | a1418ced3db797926a53ad90d3488af56ca5b203, manifest 0.7.13 |

No automatic migration or Delete path uses the new standalone OA yet. The current model and storage formats remain unchanged: Ledger 2, Journal 4, Timeline/Monitoring/Orphanic 1. No reset is required merely to retain the current tested state. The earlier 0.9.5–0.9.5.3 exploratory implementation was superseded by the legacy-compatible consolidation in 0.9.5.4. Do not rewrite or remove those commits.

## What was actually verified

The owner supplied two installed read-only diagnostic Action responses from 0.9.5.5 on 2026-12-10 UTC (2026-12-11 CET). Both reported stable independent full-alias field counts before and after OA, exactly equal to the sum of its segment counts.

| Observation | Repeated-Rename test Counter | Long-lived temperature sensor |
|---|---:|---:|
| Segments | 19 | 27 |
| Effective Ledger segments | 12 | 0 |
| Known field records | 400 | 20,365 |
| Unknown field records | 20 | 471,985 |
| Total field records (OA / DB before / DB after) | 420 / 420 / 420 | 492,350 / 492,350 / 492,350 |
| Measurements | 84 | 98,470 |
| OA logical backend reads | 65 | 72 |
| OA elapsed seconds | 0.471446 | 3.366713 |
| Independent verification difference | 0 | 0 |
| Independent verification status | PASS | PASS |

All 12 Counter Ledger segments have actual counts matching their recorded counts; the empty closed untracked Known interval is preserved. The temperature sensor's pre-baseline history remains 471,935 records. The additional two diagnostic count queries are not included in OA's metrics. The diagnostic uses the full backend-supported time range independently of the segment boundaries. Changed before/after counts are inconclusive; database errors propagate. Stable equal totals do not establish atomicity, exact point identity, or correctness of ownership classification, and do not rule out compensating errors. No raw production entity IDs, registry IDs, logs or exports are included here.

CI and these two installed read-only observations passed. Migration, Delete, conflict resolution and recovery using the new OA have not been integrated or tested live. The 0.9.4.3 E2E result is evidence for the original workflow, not acceptance of an OA-driven workflow. Empty effective Ledger segments were tested in fixtures, not independently exercised in the two installed observations. The version-specific ST-034 register entry still needs its live/CI follow-up when the living test documentation is next updated.

## Where the design became confused

The owner's concern is that the transition between chats retained implementation details but lost the original architectural intent. The assistant repeatedly focused on reconciling the new OA response with existing consumers and then suggested further refactors without consistently rechecking the already agreed design and the actual requirements of those consumers. This is a plausible explanation of the development detour, not a proven failure of the context system.

The first standalone OA was expressly approved as a complete, read-only analysis of a physical alias without time filters. In subsequent builds that useful diagnostic was increasingly treated as the only possible production interface. It combines several distinct responsibilities in one call: discover evidence, derive ownership intervals, resolve competing claims and historical exclusions, determine physical bounds, count every candidate interval, collect units, count measurements, and produce a detailed response. Compatibility work added empty closed intervals, actual measurement counts and exact legacy bounds. Those are valid requirements for some workflows, but not every caller needs all of them.

The concrete cost was exposed by the installed diagnostic metrics. The following decomposition follows the current source, with the discarded empty interval counts derived from the total read counter rather than from a per-query trace.

| Logical backend read | Counter | Temperature sensor |
|---|---:|---:|
| Full physical first/last timestamp | 1 | 1 |
| Ledger physical and logical alias lookup | 2 | 2 |
| Complete matching Ledger revisions | 1 | 0 |
| Count/units for returned nonempty scopes | 18 | 27 |
| Count/units for retained empty Known scope | 1 | 0 |
| Count/units for other empty scopes, discarded | 24 | 15 |
| Distinct measurement count for nonempty scopes | 18 | 27 |
| OA total | 65 | 72 |
| Independent diagnostic reads, outside OA | 2 | 2 |

These are logical calls, not necessarily wire requests: the Ledger revision reader batches up to 50 UUIDs per request. Current count methods instantiate and close individual InfluxDB clients. Batching may later improve performance, but the main architectural question is why a caller would need the complete analysis at all. The timings are acceptable for a full diagnostic; there is no evidence that the measured performance alone makes the integration unusable.

The assistant also briefly proposed moving Ledger evidence lookup into a new common segments module. The owner corrected the dependency direction: OA should ask Ledger for evidence about an alias, then Timeline/Monitoring for uncovered history, and classify the rest as Unknown. Ledger should not depend on OA to read or resolve its own stored evidence. Current source already broadly follows that direction through alias_segment_history(), shared revision resolution and monitored Timeline claims. This is not a reason to relocate all working Ledger functions or rewrite everything.

## Existing rules that must survive

The authoritative prior agreement is [Developer Guide — 0.9.5 ownership analysis and decision rules](../DEVELOPER_GUIDE.md#095--ownership-analysis-and-decision-rules), agreed on 2026-12-08, together with the whole-segment rules and ROADMAP. It already specifies effective Ledger claims first, Timeline with observed Monitoring for uncovered history, Unknown for insufficient or contradictory evidence, and physical backend evidence for actual records. Historical moved/deleted claims cannot be revived by Timeline fallback. The Ledger resolves complete revisions before filtering by current owner/location. Existing segment UUIDs and bounds are immutable; no splitting or joining, no spontaneous adoption, no writes by OA. Preserve exact half-open boundaries and persisted timestamp strings where identity requires them.

Do not mistake Ledger's recorded count for a fresh physical count. An empty evidence interval is not a physical conflict. A point-in-time ownership claim is not proof that a sample exists. Archived/deleted state and ambiguous claims must retain their intended protection. Protect the current live entity and all proven own data, including rename-back and post-event samples. Preserve the shared lock, Journal's durable approval/recovery workflow and independent Orphanic scan. The existing CONTRIBUTING design principles already require reuse and avoiding unnecessary abstractions.

The documentation currently describes full-history OA without range parameters and with actual counts/units. Treat the proposed functional decomposition below as an open refinement, not as a silently superseding specification. The ROADMAP header currently lags the verified manifest (0.9.5.3 versus 0.9.5.5); the source and checkpoint identify the actual baseline. Do not infer a new milestone or approval from that discrepancy.

## What OA is actually needed for

Review the required information and appropriate range of each real caller before designing its API. This table is a review result, not a new approved operation policy.

| Workflow | Ownership information required | Physical information required |
|---|---|---|
| Create / Restore | Determine own, Foreign and Unknown prior history of relevant alias(es) | Actual conflicting history and relevant counts/units as needed; protect new live records |
| Rename: source | Locate relevant own segments and untracked Unknown candidates across relevant aliases | Actual history to migrate or offer for adoption |
| Rename: target | Detect any prior Foreign/Unknown history, including non-overlapping history and zero-source cases; protect own and new live data | Existence first; reviewed counts and units as required for decisions |
| Delete / Keep | All proven owned segments and actual locations up to the deletion event; exclude later restoration history | Reviewed counts; exact approved scope |
| Merge | Ownership and protected scopes; complete segment identities and non-overlap | Actual history, verified units, temporal eligibility, reviewed scope |
| Archive / conflict Delete | Exact reviewed conflicting scopes, excluding protected history | Relevant counts, archive availability and physical verification |
| Register an observed segment | Evidence for one complete closed untracked Known interval, without reviving old claims | Nonempty interval, verified current counts/units |
| Approval revalidation | Current relevant claims and exact approved identities/revisions | Revalidate relevant physical scope; do not broaden approval |
| Recovery / COPY / DELETE verification | Existing approved plan, durable operation evidence and direct Ledger guards | Direct bounded backend counts and required content verification; no general full-history OA required |
| Orphanic Scan | None: independent physical inventory | Actual history inventory |
| Full installed diagnostic | All claims and all actual physical history | Complete field/measurement counts and units, independent total verification |

A source review identified bounded-interval use cases in ensure_ledger(), register_observed_segment(), deletion_history_segments() and potentially plan revalidation. No existing concrete caller was found that requires ownership at one timestamp. Do not implement a point API solely because it is conceivable. Recovery and physical verification already know the approved interval and should not be routed through an expensive full analysis.

## Direction for the next discussion

The owner favors OA as a coherent **collection of functions**, not one gigantic machine. The central objective remains a single shared ownership interpretation; multiple useful entry points must not become multiple competing ownership algorithms.

- Separate resolving ownership evidence and boundaries from observing physical record counts, measurement counts, units and extrema. Each caller should obtain only the information it requires. Ledger itself remains in the database, so evidence-only does not imply zero DB calls; it can avoid physical-history aggregation.
- Retain the common HistorySegment model where suitable; distinguish evidence-only information from observed physical content. Unqueried counts must not be interpreted as zero. Unknown evidence without physical bounds must not be presented as an existing data segment.
- Keep the existing complete analyze_ownership() diagnostic and its independent full-alias count comparison as a regression reference. Reuse its working revision, interval, exclusion and count mechanisms. A full diagnostic can compose smaller functions without being the required path for all callers.
- Discuss whether an optional time range is useful for actual consumers. Preserve entire immutable Ledger segment identities and bounds; a bounded query must not authorize partial writes. Exact interface, selection semantics and treatment of empty evidence remain to be designed.
- Keep Ledger, Timeline, Monitoring and backend as sources of their respective information. OA combines their evidence; Decision Logic decides the workflow; Worker performs approved operations and verifies results. Do not create a second engine or unnecessary module.
- Earlier examples such as get_owner(), get_segments(), get_owned_segments() and get_segment_details() were brainstorming, not agreed API names or an approved list of functions. No production caller integration or decomposition has yet been approved.

It is likely that the monolithic 0.9.5.x OA approach is an architectural dead end for production use, despite passing its selected tests. That is a reason to reconsider the interface and reuse the tested components, not to discard all work, undo the Ledger architecture, abandon the ownership milestone or reset history. The owner has not decided whether to refactor from 0.9.5.5 or use an earlier source as the implementation reference. The actual feature branch is preserved. Monitoring-gap optimization remains deferred without a scheduled version.

## Resume procedure

1. Verify branch, exact HEAD, manifest, current CI and open issues. Read CONTRIBUTING and the relevant Developer Guide, ROADMAP, CHANGELOG and TESTS sections, including this checkpoint. The documented rules are the authority; the current source is the authority for implemented behavior.
2. Start with the actual callers and required answers, not another speculative build. Review the proven pre-OA 0.9.4.3 paths alongside the 0.9.5.5 implementation. Propose a small coherent set of functions and shared evaluation rules; specify how read-only evidence and physical observations compose, including empty scopes and immutable Ledger identities.
3. Discuss and obtain approval of the concrete design and update the living documentation in place. Record the CI/runtime ST-034 follow-up in TESTS. Resolve the roadmap status and deferred monitoring optimization when appropriate. Keep this checkpoint as historical evidence; do not rewrite it to fit later decisions.
4. Only after explicit approval select the next version and implementation scope. 0.9.5.6 was discussed but is not approved. Use compatibility regressions, independent aggregate verification and the existing live E2E scenarios as appropriate. Do not infer migration/recovery acceptance from a green full diagnostic. No unapproved build, source change, metadata reset, main merge, tag or release.

The session ends here. No further source development is authorized by this checkpoint.
