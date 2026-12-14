# Entity History Migrator — checkpoint: 0.9.3 handover

**Date:** 2026-12-06 (CET evening)  
**Repository:** Combinatix/entity-history-migrator  
**Working branch:** feature/ownership-0.9.0  
**Integration version:** 0.9.3 (test build, not released)

This handover records the owner-approved test correction and selected runtime evidence before preparing 0.9.4. It does not authorize implementation of the next build, a metadata reset, database writes or a release. Follow [CONTRIBUTING](../../CONTRIBUTING.md) when resuming.

## Verified baseline

| Item | Value |
|---|---|
| Runtime-tested source commit | [337a20b834197cdfccc8c48b1c39d1e81506916f](https://github.com/Combinatix/entity-history-migrator/commit/337a20b834197cdfccc8c48b1c39d1e81506916f) |
| Runtime-tested ZIP | [0.9.3 source archive](https://github.com/Combinatix/entity-history-migrator/archive/337a20b834197cdfccc8c48b1c39d1e81506916f.zip) |
| Test-only correction / parent of this checkpoint | [d5e465653a0494af0e92a4d16631a2fdb9dba298](https://github.com/Combinatix/entity-history-migrator/commit/d5e465653a0494af0e92a4d16631a2fdb9dba298) |
| Previous CI | [47707695719](https://github.com/Combinatix/entity-history-migrator/actions/runs/47707695719): validate PASS, native-ha-compatibility FAIL (obsolete Ledger constant assertion) |
| Corrected CI | [47712602797](https://github.com/Combinatix/entity-history-migrator/actions/runs/47712602797): queued when handover preparation began; verify actual final outcome |
| Stable main | a1418ced3db797926a53ad90d3488af56ca5b203 (0.7.13 baseline) |
| Previous Orphanic branch | fd59146750cf27774f268c218c189a17ee223168 |

Manifest 0.9.3 was verified. The test correction replaces the obsolete fixed-name Ledger assertion with the instance-specific prefix check. No integration source, version, schemas, translations or runtime behavior changed after the installed build. No main merge or release.

## What is implemented

See [Developer Guide](../DEVELOPER_GUIDE.md) and [CHANGELOG](../../CHANGELOG.md#093--2026-12-06--ownership-infrastructure) for authoritative detail. 0.9.3 introduces a Ledger named `_ehm_ledger_{ha_instance_id}` using the HA instance ID, an initialization marker verified at Setup, cross-identity physical Ledger lookup, common Known/Unknown/Foreign history scopes, unchecked gap candidates in Journal v3, and Merge planning metadata. COPY uses default Flux tag inference instead of restricting tags to two columns. No new active conflict analysis, checked transition, ownership transfer or aggregate Repair is enabled yet.

The development cutover was performed manually. Existing earlier data is pre-baseline, not automatically Known; the former fixed-name Ledger is ignored. Do not repeat the reset or archive transition as routine startup. The Orphanic Ignore List remains separate and retained.

## Selected runtime evidence

See [TESTS](../../TESTS.md#093--ownership-infrastructure-runtime-evidence-2026-12-06), ST-018–019 and EH-056–062. Clean Start, reload, 15/15 runtime diagnostics, no-source Rename, 30-record Rename, explicit 10-record Delete and a 768-record repeated Rename across a monitoring gap passed their observed checks. These used test counters in the private production bucket; this is not isolated-bucket acceptance.

In the 23.071957-second monitoring gap, the counter continued incrementing. The two-series export verifies values 97–108 remain under the previous alias; the new alias jumps from 96 to 109. Known history moved, Unknown history did not. The four EHM stores confirm 705 Baselines, three monitoring starts/two stops, three rename jobs (two completed, one no_source), no outstanding deletion request, three unchecked scopes for two distinct gaps, and 119 ignored IDs in the Orphanic store. Gap and scope IDs persist separately; no speculative count or owner was assigned. No raw identifiers, exports, logs or storage files are committed.

## Remaining verification and limitations

- Verify corrected native HA CI and the checkpoint HEAD workflow. Do not report a green CI result until observed. Full marker count after reload was not independently reported.
- Run the opt-in disposable-bucket regression described in TESTS and Issue #5, with complete tags, fields, field types, timestamps and measurements verified. Worker count verification is not content equality or collision safety.
- Full gap evaluation, cross-owner conflict handling, Merge adoption, offline lifecycle, crash/interrupted writes, failed migration recovery, marker mismatch and general install/upgrade acceptance remain open. No 0.9.3 release acceptance is claimed. Instance-specific Ledger names do not isolate underlying shared entity history or distinguish cloned instance IDs.
- Relevant open Issues: #2 ownership reuse, #3 aggregated Repairs, #4 deferred terminology, #5 COPY content verification, #6 storage identity, #7–11 recovery/lifecycle/validation, #12 Orphanic Deletion, #13 overlap display, #14 archive editor, #15 Doctor. Check current issue state when resuming.

## Next session — prepare 0.9.4

The governing design is [ROADMAP](../../ROADMAP.md#095--ownership--conflict-resolution-staged-implementation) [^roadmap-link] and the [planned architecture](../DEVELOPER_GUIDE.md#planned-architecture-changes). Owner reconfirmed the simple rule: migrate proven own history automatically only when safe; present relevant Unknown or Foreign history for an explicit decision; no actual records means no gap Repair. The gap test validates the need for that rule. A compatible Unknown gap may be offered Merge, Archive or Delete, without treating temporal continuity as proof of ownership. Resolve precise action semantics, evidence, revalidation, priority, durable checked/adoption state and collision safety before implementation.

Owner also requested trace messages including the actual Ledger measurement name:

```text
LEDGER '_ehm_ledger_<ha_instance_id>' INITIALIZED
LEDGER '_ehm_ledger_<ha_instance_id>' VERIFIED
```

This logging change is planned for 0.9.4; not implemented. Do not publish actual instance IDs in GitHub evidence.

1. Verify branch, manifest, current CI and open issues.
2. Review exact source against the Developer Guide, especially analysis admission on Create/Rename/Restore, Journal scope status, physical Ledger ownership and write/recovery paths.
3. Propose a concrete 0.9.4 scope and test matrix for owner approval; 0.9.5 aggregation remains provisional.
4. Preserve current storage and existing history unless a separate explicit decision requires changes. No build has been approved beyond the test-only correction.

## Handover verification addendum — 2026-12-06

The corrected source/test baseline CI [47712602797](https://github.com/Combinatix/entity-history-migrator/actions/runs/47712602797) was subsequently observed complete: validate PASS and native-ha-compatibility PASS. The initial checkpoint commit `2bd30cf7326d7b5c6e480326ddcb0ac1eea3be00` changes only documentation relative to that passing test commit. Its workflow [47712778050](https://github.com/Combinatix/entity-history-migrator/actions/runs/47712778050) was still in progress at verification. All integration files are identical to the runtime-tested commit; verify the latest documentation HEAD workflow on resumption. Full database content verification remains outstanding.

[^roadmap-link]: Link maintenance, 2026-12-14: the original `#094--ownership--conflict-resolution-planned` heading was superseded by the staged ownership milestone; the link now points to its current successor. The historical decisions and evidence above are unchanged.
