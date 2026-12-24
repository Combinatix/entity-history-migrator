# Entity History Migrator — Test Register

**Last updated:** 2026-12-24 (0.9.5.19 Eventor A2)
**Last stable packaged build:** `0.7.13` (prior testing baseline)  
**Feature-branch candidate:** `0.9.5.19` (ST-048)

**Previous installed candidate:** `0.9.5.18` (ST-047, E2E 14/14 PASS, lock probe PASS)

**Earlier installed candidate:** `0.9.5.13` (ST-042, grouped E2E 14/14 PASS)

**Previous candidate:** `0.9.5.10` (exact-source CI PASS; all seven installed groups PASS, 14/14 scenarios and verified cleanup)
**Previous candidate:** `0.9.5.9` (exact-source CI PASS; installed setup/reload, lock probe and five selected E2E scenarios PASS; remaining acceptance checks open)
**Previous candidate:** `0.9.5.8` (exact-source CI PASS, installed setup/lock probe PASS, live E2E 14/14 PASS; controlled interruption/restart pending)
**Previous candidate:** `0.9.5.7` (single manifest version source; installed acceptance not recorded)
**Previous verified development baseline:** `0.9.5.6` (exact-source CI PASS, installed lock probe PASS and live E2E 14/14 PASS)
**Previous experimental analysis build:** `0.9.5.5` (CI PASS; two installed aggregate verification probes PASS; monolithic OA implementation discontinued)
**Previous candidate:** `0.9.4.3` (CI PASS; live HA E2E 14/14 PASS; scope and limitations below)  
**Previous diagnostic runtime baseline:** `0.9.4.1` (CI, runtime upgrade and 23/23 diagnostic Action passed)    
**Previous candidate:** `0.9.4-dev.4` (selected runtime regressions passed; limitations below)  
**Previous candidate:** `0.9.4-dev.3` (CI passed; Repair opens; tracked foreign target Archive blocked by Ledger protection)  
**Previous candidate:** `0.9.4-dev.2` (selected runtime regressions passed; conflict Repair initialization failed)  
**Previous build:** `0.9.3` (selected runtime regressions PASS; corrected CI PASS; complete database safety pending)  
**Previous clean-start build:** `0.9.2` (selected runtime regressions PASS)  
**Previous transition build:** `0.9.2-dev.1` (Ledger archive Action completed)  
**Previous monitoring build:** `0.9.1` (selected runtime checks passed)  
**Previous lifecycle build:** `0.9.0` (selected runtime scenarios PASS; remaining scenarios below)  
**Previous development baseline:** `0.8.23` (CI, idle reload and synthetic runtime synchronization PASS; remaining DB scenarios open)  
**User-reported Orphanic test versions:** `0.8.0` (first scan failed), `0.8.1` (111 orphans displayed)  
**Historical migration write-test baseline:** `0.7.7` (broader write workflows; later individual results below)  
**Integration:** `entity_history_migrator`  
**Backend:** InfluxDB Flux  
**Runtime target in the recorded tests:** private production bucket (name redacted)  
**InfluxDB environment:** InfluxDB OSS 2.9.1; organization name omitted

Test evidence register, not an automated suite. Distinguishes direct runtime evidence, user reports, static/isolated checks and native HA compatibility. No full pytest/HA integration suite. See [CONTRIBUTING](CONTRIBUTING.md) for validation and recording rules.

## Status legend

| Status | Meaning |
|---|---|
| **PASS** | Successful runtime result is supported by a log, data export or other direct evidence. |
| **PASS — user confirmed** | The user explicitly ran the scenario and reported success; the available trace may not contain a dedicated event for it. |
| **PASS — static** | Source, schema, translations or isolated algorithm checks passed; this is not a full Home Assistant runtime test. |
| **PASS — historical** | A previous project checkpoint records the test as passed; the original detailed evidence is not included with this register. |
| **PARTIAL** | Part of the scenario passed, but the full behavior was not verified. |
| **FAIL** | The test exposed a defect in the listed version. Keep the failure in the history even if a later version fixes it. |
| **NOT TESTED** | No supporting test evidence is currently available. |
| **ACCEPTED LIMITATION** | The behavior is understood and intentionally not addressed in the current architecture. |
| **DEFERRED — ORPHANIK** | Historical status: detection assigned to the independent scanner rather than Worker. |
| **COVERED — EH-XXX** | A formerly open follow-up scenario has now been exercised; see the linked runtime-test entry. |

## Runtime tests

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| EH-001 | Normal rename and Ready migration | 0.7.2 | **PASS** | `counter.test_entity` → `counter.test_entity_renamed`. 4,410 Influx backend records (735 HA measurements) copied. COPY verification passed; source interval DELETE verification passed; source was empty afterward. Trace: 2026-11-08 09:13 UTC. |
| EH-002 | Rename back with two ownership intervals | 0.7.2 | **PASS** | `_bbb` → original entity. Two intervals, 4,410 + 552 = 4,962 backend records (827 HA measurements). Both intervals passed COPY and DELETE verification. Trace: 2026-11-08 09:20–09:21 UTC. |
| EH-003 | Multi-event timeline containing rename, delete and restore | 0.7.3 | **PASS** | Seven lifecycle events were processed: rename, rename, delete, restore, delete, restore, rename. Five ownership windows were derived: one Ready and four No source. 1,662 records in the Ready window were copied and source deletion verified. Trace: 2026-11-08 11:55 UTC. |
| EH-004 | Delete and restore of the same Registry entry | 0.7.3 | **PASS** | Delete/restore events were recorded against the stable `registry_entry_id`; restored ownership begins at the restore event, leaving the deletion gap unowned. The timeline and worker output show the resulting intervals. Trace: 2026-11-08 09:28–11:31 UTC. |
| EH-005 | Startup reconciliation of lifecycle changes missed while integration was unloaded | 0.7.3 | **PASS** | Runtime trace contains `REGISTRY RESTORE RECONCILED`, `REGISTRY RENAME RECONCILED` and `REGISTRY DELETE RECONCILED`. This verifies the observed individual reconciliation cases; it does **not** prove that multiple different renames while unloaded can be reconstructed. |
| EH-006 | Deletion Repair decision recording | 0.7.5–0.7.6 | **PASS** | Trace records `DELETION DECISION START` followed by `DELETION DECISION DONE` for Delete decisions. This confirms decision processing was completed; it should not be treated as a separate proof of every possible historical-data deletion boundary. |
| EH-007 | Rename analysis after the 0.7.5/0.7.6 worker regression | 0.7.6 | **FAIL** | Rename processing repeatedly failed before history analysis with `TypeError: delete_deletion_history() takes 3 positional arguments but 6 were given`. The same revision reached at least 11 retries. Trace: 2026-11-08 13:35–14:12 UTC. |
| EH-008 | Regression fix and recovery of the pending rename | 0.7.7 | **PASS** | After installing 0.7.7, the pending revision resumed at attempt 12, initialized the ledger, completed timeline analysis and exposed the expected conflict. No further `TypeError` occurred. The subsequent Merge completed. Trace: 2026-11-08 14:22 UTC onward. |
| EH-009 | Unknown target-history conflict detection | 0.7.7 | **PASS** | For `sensor.test_voltage`, analysis found 33,885 proven source records and 460,828 unknown target records. Both sides used unit `V`; result was `conflict`, with Merge allowed. Trace: 2026-11-08 14:22 UTC. |
| EH-010 | Merge of proven source history with existing target history | 0.7.7 | **PASS** | 33,885 source records copied into a target that already contained 460,828 records. Target verification reached 494,713 records; source interval was then deleted and verified empty. Trace: 2026-11-08 14:32 UTC. |
| EH-011 | Merge with multiple ownership windows and a small unknown target segment | 0.7.7 | **PASS** | In a later scenario, 494,713 proven source records were merged while 1,965 unknown target records were retained. A further 4,060-record known interval was also migrated. Final target count was 500,738; source intervals were verified empty. Trace: 2026-11-08 15:29 UTC. |
| EH-012 | Conflict Delete: remove unknown target history, then migrate proven history | 0.7.7 | **PASS** | 2,350 unknown target records were deleted and verified absent. Proven source intervals (496,678 + 4,060 + 90 records) were copied, verified and deleted from their source locations. Final target count was 500,828. Trace: 2026-11-08 15:31 UTC. |
| EH-013 | Archive conflicting history to a custom target | 0.7.7 | **PASS** | 41,380 unknown target records were copied to `sensor.test_voltage_archive`, verified, then removed from the original target. Proven source history was migrated to the selected target. Final target count: 500,898; archive count: 41,380. Trace: 2026-11-08 15:33 UTC. |
| EH-014 | Rename after archive and subsequent migration of known intervals | 0.7.7 | **PASS** | After the archive operation, a rename to the archive alias exposed the retained 41,380 records as unknown conflict history. A subsequent rename back to the original entity produced six Ready windows and migrated 501,008 proven records. Trace: 2026-11-08 15:34–15:36 UTC. |
| EH-015 | Ignore a conflict, then rename the entity again | 0.7.7 | **PASS — user confirmed** | The user tested: rename to an existing entity ID with unknown history → choose Ignore → rename again to a different ID. The user confirmed that ignored unknown history remained untouched and only known history was migrated. The supplied trace supports the later rename/migration behavior, but does not contain a dedicated `IGNORE` log event; the explicit Ignore result is recorded from the user's test report. |
| EH-016 | Measurement counts versus Influx backend record counts | 0.7.2–0.7.7 | **PASS** | Runtime analysis reports these separately. Examples: 4,410 records / 735 measurements; 4,962 / 827; 33,885 / 6,777. These are different quantities and must not be interchanged. |
| EH-017 | Same-unit history compatibility | 0.7.7 | **PASS** | The live Merge analysis compared source and target units `V` and allowed Merge. This verifies the compatible-unit path only. |
| EH-021 | Incompatible physical quantities block Merge; rename-back preserves the conflict | 0.7.7 | **PASS — user confirmed** | Source `sensor.test_current` (Current, `A`, 181 measurements) was renamed onto `sensor.test_voltage_archive` (Voltage, `V`, 8,276 unknown measurements). The Repairs dialog correctly identified physical quantities Current vs Voltage, showed `Units compatible: No`, and did not offer Merge. After renaming back to the original entity ID, the histories separated again and the conflicting target history remained unchanged. Evidence: user confirmation and screenshot a project screenshot (not included in this repository), 2026-11-08. |
| EH-022 | Rename A → B → A while the integration is unloaded | 0.7.7 | **FAIL** | The integration was disabled; `history_migrator_test` was renamed to `history_migrator_test_disaster` and then back to its original ID before the integration was re-enabled. Startup reconciliation did not record either intermediate rename and did not expose the intermediate history as an unknown-history conflict. This is expected to be unrecoverable from the final entity ID alone; the current startup check compares the last timeline alias with the current Registry alias. User-reported runtime test, 2026-11-08. |
| EH-023 | Deletion of an entity while the integration is unloaded | 0.7.7 | **FAIL** | The integration was disabled and `history_migrator_test2` was deleted. After re-enabling the integration, no deletion event was reconciled. Source review found that startup reconciliation skips deleted Registry entries when `timeline.latest_event(deleted_entry.id)` is `None`; the entity’s prior Timeline state has not yet been confirmed. User-reported runtime test, 2026-11-08. |
| EH-024 | Repairs confirmation flow: conflict actions and deleted-entity decisions | 0.7.8 | **NOT TESTED** | Verify Main dialog → confirmation dialog → Confirm executes the action and closes the flow without a third dialog. Cover Merge, Delete, Ignore, custom archive confirmation, deletion Delete and deletion Keep. Cancel must not save a decision or enqueue a write. |
| EH-025 | First seen / Last seen for every physical entity ID involved in a Repair | 0.7.8 | **NOT TESTED** | Verify timestamps come from complete InfluxDB history, are displayed in HA local time, and are shown per physical source alias plus target. Check conflict and deletion Repairs, including multiple source/physical IDs and entities with no history. Verify count format `181 measurements (1,234 records) · A`. |
| EH-026 | 0.7.10 Repairs text rendering and Confirm delete warning | 0.7.10 | **PARTIAL** | User deployed and reviewed 0.7.10. No further objections were reported except that the Rename historical data form still displayed the repeated Source / Target database history blocks. The user reported the rest of the dialog changes as acceptable. |
| EH-027 | 0.7.11 Repairs Entity ID / Entity History terminology and Rename historical data form cleanup | 0.7.11 | **PARTIAL — user confirmed** | The user deployed 0.7.11 and supplied screenshots confirming Old Entity ID / New Entity ID, the Old/New Entity History wording, the Archive Entity ID input, removal of Source / Target database history from the Rename historical data form, and correct visible line breaks. The deleted-entity Repair and custom-field validation were not explicitly exercised. |
| EH-028 | 0.7.12 concise confirmation-dialog wording and layout | 0.7.12 | **PARTIAL — user confirmed** | User reviewed the deleted-entity Confirm deletion dialog and approved its concise structure, counts, Entity ID, warning and Confirm / Back actions. The screenshot exposed that the proven time range was still displayed as raw UTC ISO timestamps; corrected in 0.7.13. Other confirmation dialogs were not all reviewed. |
| EH-029 | 0.7.12 custom archive confirmation Back navigation | 0.7.12 | **NOT TESTED** | From the final archive confirmation, select `← Back`. It must return to the Archive Entity ID form and retain the previously entered value. |
| EH-030 | 0.7.12 concise Rename historical data form description | 0.7.12 | **NOT TESTED** | Verify the custom archive form clearly describes archiving the existing target history, migrating source history to the target, archive verification/deletion order, and Archive Entity ID constraints. Confirm the source and target IDs remain on separate lines and the form field/validation are unchanged. |
| EH-031 | 0.7.13 local-time formatting for all Repairs date/time values | 0.7.13 | **NOT TESTED** | Review first/last-seen values and deletion ownership ranges on the initial issue, deletion review/failure, Confirm delete and Confirm keep screens. All must use the Home Assistant configured timezone and `YYYY-MM-DD HH:MM:SS TZ`, with no fractional seconds. Check both CET and CEST if practical. |
| EH-032 | ESPHome firmware update removes a sensor from a device | 0.7.13 | **NOT TESTED** | Baseline: an ESPHome sensor is registered in HA and has existing InfluxDB history; Entity History Migrator is loaded. Remove only that sensor from ESPHome YAML, upload the updated firmware and wait for HA to refresh the device/entities. Verify whether HA actually removes its Entity Registry entry (not merely marks it unavailable); if removed, Migrator must record the deletion lifecycle event and create a deleted-entity Repairs issue offering the configured Delete / Keep decision. Verify the InfluxDB history remains intact until the user confirms a destructive action. Capture Registry state, issue screenshot, journal/log timestamp and relevant history counts. If the entity is merely unavailable, record that distinct result; a deletion Repair should not be expected. |
| EH-033 | Orphanic manual full scan and one aggregated Repairs issue | 0.8.0 preview | **NOT TESTED** | Add old InfluxDB records for multiple physical IDs absent from the live Registry; press Orphanic Scan. Confirm only one Repairs issue with count, first/last sample timestamps and record counts. Confirm scanner does not read Timeline, Journal or Ledger and makes no write/delete calls. |
| EH-034 | Orphanic Ignore selected + persisted editable Ignore List | 0.8.0 preview | **NOT TESTED** | Select every second orphan in aggregated Repairs, choose Ignore selected, then verify those IDs disappear while others remain. Restart HA and check ignore entries persist. From EHM Configure → Orphanic — Ignored entities, remove selected IDs; a fresh scan must restore findings for existing orphans. |
| EH-035 | Orphanic Recheck again, failure retention, scope and zero-result cleanup | 0.8.0 preview | **NOT TESTED** | Trigger Recheck again after history moved or removed by an external action, confirm stale findings clear only after a successful scan. Simulate unavailable InfluxDB; the last confirmed findings must remain. Verify the selected InfluxDB bucket identity scopes ignored IDs, and the issue closes after a successful zero-orphan scan. |
| EH-036 | Initial Orphanic full scan fails on Flux time-column count | 0.8.0 preview (before fix 3986b82) | **FAIL** | First scan on 2026-11-29 at 20:44 local time changed status from `not_scanned` to `scanning` to `error`. Home Assistant log: `FluxQueryException: ('unsupported aggregate column type time', '')` from `_inventory_query` using `count(column: "_time")`. No database write occurred; scan findings were preserved. Fixed in feature commit `3986b82` by mapping each record to numeric `_value=1` and counting `_value`; HA runtime retest remains pending. |
| EH-037 | Retest Orphanic numeric Flux count and complete inventory | 0.8.1 test build | **PARTIAL — user confirmed** | User reported Orphanic functioning and showed a Repairs dialog with **111 orphaned Entity IDs**, including first/last sample timestamps and record counts; screenshots confirm first 20 and remaining 91 in previous UI. The previous time-column error did not block this scan. Detailed numeric accuracy against independent InfluxDB queries and all other database safety scenarios remain unverified. |
| EH-038 | Orphanic domain-grouped Repairs menu and Migrator-style navigation | 0.8.2 test build | **PARTIAL — user confirmed** | With nonignored orphans spanning multiple domains, verify primary menu lists each domain with correct count sorted descending and Recheck again. Select a domain; secondary form should show only its IDs. Submit selection; tertiary should show Confirm, ← Back and ← Domains. ← Back must preserve selected values; ← Domains must not change Ignore List. Confirm must ignore only selected IDs; no history writes, and all other domains remain visible. Restart HA, confirm Ignore List persists. |
| EH-039 | Orphanic checked LIST multi-select and Action→Submit behavior | 0.8.3 test build | **NOT TESTED** | Open Repairs and select a domain. Confirm LIST renders visible checkbox rows (not a dropdown), all currently active orphan IDs are preselected, unchecking removes one from the submission, and Action appears below the list with only Ignore selected. Submit should immediately ignore exactly checked IDs, without a tertiary confirmation, leaving deselected IDs visible in the issue. An empty list or unsupported action must be rejected. No history deletion. |
| EH-040 | Orphanic common-prefix group selection and explicit confirmation | 0.8.4 test build | **PARTIAL — user confirmed** | User screenshot confirmed grouped checkbox rows render, but this UI does not match the intended navigation. Original test scope: verify groups of two or more first, individual IDs below, no Other group, no initial selection, Action below. Select a group and individual ID; Submit shows exact expanded IDs without saving. Back preserves unchanged selections; Domains cancels. Confirm updates only reviewed IDs. Test empty/stale selection and unchanged InfluxDB history. |
| EH-041 | Recursive Orphanic prefix navigation | 0.8.5 test build | **PARTIAL — user confirmed** | Verify groups are native menu entries, two-or-more threshold, compressed levels, mixed Individual entities only, unchecked leaf IDs, Back at each level and from review, stale selection rejection, and Ignore only after Confirm. Isolated Python tests are included; User confirmed recursive navigation is practical, device-sized leaf groups fit on screen, and requested all selected by default. Other runtime checks remain pending. |
| EH-042 | State Machine union, preselection, Delete notice and recursive Ignored entities | 0.8.6 | **PARTIAL — user confirmed** | Recheck removes sun.sun from findings; disabled Registry entities remain protected. Check all initial leaf IDs selected, deselection survives Back, Delete only shows information, and confirmed Remove affects exactly reviewed ignored IDs and requests a scan. No historical data changes. User reports 0.8.6 working and approves menu structure; requests removal of additional confirmation steps. Individual State Machine and persistence checks not explicitly reported. |
| EH-043 | Orphanic direct Submit and conditional Delete warning | 0.8.7 | **PARTIAL — user confirmed** | Ignore and Remove commit exactly checked IDs on Submit without a confirmation step; Remove requests a scan. Delete shows warning only when selected on supported HA versions (dropdown warning on older versions) and Submit displays Not implemented yet. Back remains unchanged; reject stale/empty selections; no history writes. | User confirmed conditional visibility and tested the ConstantSelector substitution locally; approved its appearance and requested final warning wording and native Close.
| EH-044 | Orphanic plain-text Delete warning and terminal Close | 0.8.8 | **PARTIAL — user confirmed** | Verify exact warning text appears only for Delete, without disabled input styling. Delete Submit shows Not implemented yet with only native Close; Ignore and Remove retain their native Close notices. Leaf and group Back navigation remains unchanged. No history writes. User reports 0.8.8 working excellently; individual checks not separately reported. |
| EH-045 | Orphanic Select All and field-record count labels | 0.8.9 | **PARTIAL — user confirmed** | In both Repairs and Configure, verify Select All at root and nested grouped levels, correct count, all checked, flat IDs, Back to originating menu, no redundant leaf entry, exact deselected-ID handling across domains, stale menu rejection, and empty Ignore List. Counts must use last scan, preserve ID values and show unknown for missing cached counts. Delete remains informational. User confirmed Select All and Ignore List actions in Repairs and Settings; other details not separately confirmed. |
| EH-046 | Module names, General settings and shared TraceLog | 0.8.10 | **NOT TESTED** | Verify diagnostic names and existing Entity IDs/unique IDs, prefixed Repairs, independent option changes preserving all existing keys, trace prefixes and rotation, Orphanic scan/Ignore/Remove, and unchanged Migrator behavior. |
| EH-018 | Repairs first-screen rendering and labels | 0.7.3 | **PASS** | The user confirmed that after a browser refresh (F5), the deletion Repair displayed its title, description and readable action labels. The test dialog showed 2,296 measurements, 13,776 backend records, four ownership intervals and the Delete/Keep choices. The 0.7.4 confirmation-screen experiment was discarded and was not deployed. |
| EH-019 | Ownership algorithm scenarios | 0.7.7 audit | **PASS — static** | Separate algorithm checks covered normal rename, rename-back, delete/restore and invalid timeline continuity. These were isolated checks, not full Home Assistant integration tests. |
| EH-020 | Restart recovery after COPY-before-DELETE | 0.6.x | **PASS — historical** | The previous checkpoint records successful restart recovery for Ready and Merge writes after COPY but before source DELETE. This has not been independently repeated against 0.7.7. |

## Static and package checks

| ID | Check | Version | Status | Result / evidence |
|---|---|---:|---|---|
| ST-001 | Python syntax compilation | 0.7.7 | **PASS — static** | All 16 Python files passed `compileall`. |
| ST-002 | JSON validity | 0.7.7 | **PASS — static** | `manifest.json`, `strings.json` and `translations/en.json` parse as valid JSON. |
| ST-003 | Translation consistency | 0.7.7 | **PASS — static** | `strings.json` and `translations/en.json` are identical; required Repairs placeholders are present. |
| ST-004 | Version consistency | 0.7.7 | **PASS — static** | `manifest.json` and `const.py` both declare `0.7.7`. |
| ST-005 | Package contents | 0.7.7 | **PASS — static** | Expected integration modules and brand assets are present in the installation ZIP. |
| ST-006 | TODO/FIXME/XXX scan | 0.7.7 | **PASS — static** | No such markers were found. The audit did note one apparently unused import: `STATUS_FAILED` in `engine/worker.py`. |
| ST-007 | Full Home Assistant import/integration test suite | 0.7.7 | **NOT TESTED** | The audit environment did not contain Home Assistant Core, `influxdb-client` or `voluptuous`. Full imports and HA integration tests could not be run. |
| ST-008 | Full-history timestamp query and local-time formatting | 0.7.8 | **PASS — static** | Added a read-only backend method that obtains min/max `_time` for each exact physical entity ID across the full bucket history; Repair formatting converts UTC ISO timestamps to the HA local timezone. No live InfluxDB query was available in the build environment. |
| ST-009 | Repairs flow and translation consistency | 0.7.8 | **PASS — static** | All conflict actions now have an explicit confirmation screen; deleted-entity Keep now also has a confirmation screen. Confirmation buttons are labelled `Confirm` and cancellation returns to the main Repair menu. The accepted action closes the flow; translations are present and `strings.json` matches `translations/en.json`. Runtime behavior remains EH-024. |
| ST-010 | Python syntax, JSON and version consistency | 0.7.8 | **PASS — static** | `compileall` passed; `manifest.json`, `strings.json` and `translations/en.json` parse; translation files are byte-identical; manifest and `const.py` both declare `0.7.8`. |

| ST-011 | 0.7.9 Repairs wording, confirmation history-block removal and Back navigation | 0.7.9 | **FAIL** | The static checks missed literal `\n` sequences in the main conflict dialog description. Home Assistant displayed the escape sequences instead of line breaks. Corrected in 0.7.10. |
| ST-012 | 0.7.11 Repairs terminology, custom-dialog cleanup and translation consistency | 0.7.11 | **PASS — static** | `Old Entity ID`, `New Entity ID`, `Old Entity History`, `New Entity History`, `Archive Entity ID`, `Archive Entity History` and `Deleted Entity ID` are used consistently in the relevant Repairs text. The Rename historical data description contains no Source / Target database history blocks or their placeholders. JSON parses and English translation files are identical. Runtime display remains EH-027. |
| ST-013 | 0.7.12 Python syntax, JSON, translation, placeholder and package checks | 0.7.12 | **PASS — static** | All Python files compile; `manifest.json`, `strings.json` and `translations/en.json` parse; the English files are byte-identical; manifest and `const.py` agree on 0.7.12; all revised confirmation placeholders are supplied; ZIP integrity passes. |
| ST-014 | 0.7.12 Repairs translation-key and menu-option audit | 0.7.12 | **PASS — static** | The custom archive confirmation now requests `back_to_custom`, matching its translation and `async_step_back_to_custom` handler. `deletion_review` and `deletion_failed` are retained because the flow selects them dynamically from persisted request status. No unused Repairs menu-option translation was found after the correction. |
| ST-015 | 0.7.13 Repairs timestamp display consistency | 0.7.13 | **PASS — static** | First/last-seen and deletion range start/stop placeholders all use the same `_format_repairs_timestamp` helper, which parses ISO values, converts them with Home Assistant `dt_util.as_local`, and formats `%Y-%m-%d %H:%M:%S %Z`. Invalid values display `Unavailable`; internal UTC storage and logs are unchanged. |
| ST-016 | Orphanic database driver isolation: scan calls HistoryBackend, not Flux | 0.8.1 test build | **NOT TESTED** | Check that `OrphanicManager` receives `HistoryBackend`, calls only `list_physical_history()` for database reads and uses `backend.storage_identity`. `HistoryBackend` defines the abstract inventory contract; Flux query/record parser live only in `backends/influxdb_flux.py`. Run `python scripts/validate.py` and re-test actual scan (EH-037); do not claim live compatibility with any future backend without testing it. |

## Follow-up regression tests

These are gaps in test evidence, accepted limitations, historical audit findings or proposed capabilities. Implementation alone does not establish a runtime PASS. Unscheduled ideas are backlog candidates, not approved milestones; see [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) and [ROADMAP](ROADMAP.md).

| ID | Scenario | Status | Notes |
|---|---|---|---|
| FUT-001 | Orphanic: enumerate every physical `domain/entity_id` in InfluxDB and compare it with the current Entity Registry and State Machine | **PARTIAL — EH-037** | Originally a proposal; implemented scanner displayed 111 orphans in 0.8.1. Independent inventory completeness and numeric accuracy checks remain pending. |
| FUT-002 | Orphanic: retrieve actual first and last sample timestamps for each physical entity | **NOT TESTED** | Must use actual Influx `_time` values, not ownership boundaries or ledger `created_at`. |
| FUT-003 | Storage identity mismatch between an existing journal and a newly selected InfluxDB target | **NOT TESTED** | Rename journal entries are not yet bound to the selected storage identity. This is an audit finding and requires a future fix/test. |
| FUT-004 | Multiple different renames while the integration is unloaded | **ACCEPTED LIMITATION** | Tested A → B → A while unloaded. The final Registry state cannot reveal the intermediate alias. The user explicitly chose to retain this limitation and not complicate the main Worker. |
| FUT-005 | Merge blocked for incompatible physical units | **COVERED — EH-021** | Confirmed in 0.7.7: Current (`A`) versus Voltage (`V`) blocked Merge; rename-back preserved the conflicting history unchanged. |
| FUT-006 | Restart recovery during Delete, conflict Delete and Archive writes | **NOT TESTED** | Historical restart recovery evidence covers Ready and Merge only. |
| FUT-007 | Entity Registry deletion/restore racing with a write already in progress | **NOT TESTED** | Audit identified a possible journal-state consistency race; no runtime reproduction is recorded. |
| FUT-008 | Revalidate a custom archive entity ID if Home Assistant claims it after approval but before writing | **NOT TESTED** | Historical audit identified a missing Registry check. 0.8.22 added Registry and State Machine revalidation before archive writes and target deletion (see CHANGELOG); the live race regression remains untested. External changes during database requests cannot be atomically prevented. |
| FUT-009 | User-facing recovery flow for a persisted failed write | **NOT TESTED** | Failed writes are not automatically retried; no dedicated recovery Repair exists yet. |
| FUT-010 | Trace-file failure (disk full / open error) must not interrupt a database operation | **NOT TESTED** | Earlier audit identified incomplete isolation. In 0.8.23, `TraceLog` catches and logs file-write exceptions in sync/async paths; live disk-failure behavior remains untested. |
| FUT-011 | Malformed individual timeline or journal rows | **NOT TESTED** | Top-level storage validation exists, but per-row schema validation is incomplete. |
| FUT-012 | Enforce all declared backend capabilities before using a backend operation | **NOT TESTED** | The engine checks only some declared capabilities. |
| FUT-013 | Display temporal overlap between history ranges | **NOT TESTED** | Not included in the 0.7.8 UI scope. First seen / Last seen display is implemented in 0.7.8; overlap visualization remains a separate possible enhancement. |
| FUT-014 | Detect orphaned history left by entity deletion during downtime | **IMPLEMENTED SCANNER — scenario NOT TESTED** | Orphanic now compares physical history IDs with Registry and State Machine. Verify the specific downtime-deletion scenario; the scanner does not reconstruct missed lifecycle events. |
| FUT-015 | Orphanic: Recheck again (original per-issue proposal) | **IMPLEMENTED — aggregated issue; full runtime edge-case coverage pending** | Original 0.7.12 proposal superseded by a single aggregated Repair. Recheck requests a fresh inventory vs Registry and live State Machine subject to the Migrator gate; unsuccessful scans retain confirmed findings unless independently invalidated. See [Developer Guide — Orphanic](docs/DEVELOPER_GUIDE.md#orphanic). |
| FUT-016 | Rename historical data: fixed Entity ID domain in Archive Entity ID field | **PROPOSED — no version assigned** | Match the standard Home Assistant entity-ID editor style: display the domain (e.g. `sensor.`) as a non-editable prefix and allow editing only the object ID. Pre-fill the current suggested archive name; combine the fixed domain and entered object ID before running all existing full-ID, domain, Registry, Timeline and InfluxDB availability checks. Use a native Home Assistant selector if it supports this in a Repairs form, without a custom frontend. Copy / Restore icons are optional polish, not a functional requirement. |
| FUT-017 | Migrator Action dropdown navigation | **PROPOSED — no version assigned** | Reuse the Orphanic native Action dropdown with ← Back followed by Submit in suitable Migrator forms. Preserve in-progress selection and form values when navigating back; avoid custom frontend changes. Do not alter existing Migrator flows until separately agreed. |
| FUT-018 | Aggregated Migrator Repairs and bulk resolution ([Issue #3](https://github.com/Combinatix/entity-history-migrator/issues/3)) | **PLANNED — 0.9.x** | Multiple deletions, individual/subset/Select All, mixed Keep/Delete decisions, new entries or restoration during an open dialog, independently eligible conflict actions, stale approvals, partial failure, reload/restart, legacy per-entity Repair reconciliation, ownership and Orphanic gate regressions. Real destructive tests only in an isolated bucket. Detailed design pending approval. |

## Version 0.7.9 — Repairs UI refinement build

**Scope:** Follow-up wording and layout refinements requested after reviewing the 0.7.8 screenshots. No migration engine behavior changed.

- Main conflict dialog heading is `Existing history conflicts with the new entity ID`.
- Old/new entity summaries retain the format `measurements (records) · unit` and show First seen / Last seen on separate lines.
- Confirmation dialogs no longer repeat Source / Target / Database history blocks; concise operation descriptions and counts remain.
- Navigation from confirmation screens is labelled `← Back` and returns to the relevant prior screen.
- The concise Merge confirmation wording requested by the user is retained.
- Worker, Timeline, Journal, Ledger and startup reconciliation remain unchanged.
- Runtime validation is pending; see EH-024 and EH-025.

**Scope:** Repairs dialogs and read-only history timestamp display. The migration Worker, Timeline, Journal, Ledger and startup reconciliation were not changed.

- Standardized conflict and deletion decision flows as Main dialog → confirmation dialog → Confirm/Cancel.
- Added an explicit confirmation step for keeping deleted-entity history; it no longer records Keep immediately from the main menu.
- Confirmation actions close the Repair flow after the decision is accepted; no additional success dialog is requested by the integration.
- Added per-physical-entity First seen / Last seen values from the full InfluxDB history, displayed in the Home Assistant local timezone.
- Added measurement and backend record counts in the form `181 measurements (1,234 records) · A`.
- Custom archive selection still requires its entity-ID input form, followed by a final confirmation dialog.
- Live Home Assistant / InfluxDB runtime validation is pending in EH-024 and EH-025.

## Version 0.7.10 — Repairs wording and terminology correction

**Scope:** Repairs UI text and labels only. No migration algorithm or database write behavior changed.

- Fixed the main conflict dialog description: literal `\\n` sequences are now actual line breaks.
- Reworded the conflict **Confirm delete** warning: pressing **Confirm** explicitly deletes the existing conflicting history and then migrates the source history.
- Replaced ambiguous physical-quantity `Unknown` labels with `Not identified`.
- Displayed `No unit` when the backend metadata confirms that no unit is configured. Missing unit metadata remains `Not identified`.
- Added `Dimensionless` for recognized percentage/ratio/dimensionless unit classes and `Count` for an explicitly identified count unit. A missing unit is never treated as proof of a dimensionless quantity.
- Kept the existing `← Back` navigation unchanged.
- Worker, Timeline, Journal, Ledger, backend write workflows and startup reconciliation remain unchanged.
- Orphanik `Recheck again` remains deferred design work; it is documented separately and is not implemented in this build.
- The user subsequently deployed and reviewed 0.7.10. The main dialog wording and Confirm delete text were accepted; the Rename historical data form still displayed Source / Target database history, recorded as the remaining issue in EH-026 and corrected in 0.7.11.

## Version 0.7.11 — Repairs terminology and custom-dialog cleanup

**Scope:** Repairs wording only. No migration algorithm, database write behavior or lifecycle processing changed.

- Replaced the ambiguous `Old name` / `New name` labels with `Old Entity ID` / `New Entity ID`.
- Standardized history terminology as `Old Entity History`, `New Entity History` and `Archive Entity History` where history is named explicitly.
- Renamed the custom archive input label and related validation wording to `Archive Entity ID`.
- Changed deleted-entity Repair headings to `Deleted Entity ID`.
- Removed the repeated `Target database history` and `Source database history` blocks from the **Rename historical data** form. The operation summary, custom Archive Entity ID input, validation and final confirmation remain.
- Preserved the approved line-break layout and the existing `← Back` navigation.
- Worker, Timeline, Journal, Ledger, backend write workflows and startup reconciliation remain unchanged.
- Orphanik and its `Recheck again` action remain deferred and are not implemented in this build.
- Home Assistant runtime validation is pending in EH-027.

## Version 0.7.12 — concise confirmation dialogs and translation cleanup

**Scope:** Repairs confirmation wording and one custom-archive navigation correction. No migration algorithm, database write behavior, Worker, Timeline, Journal, Ledger or startup-reconciliation behavior changed.

- Shortened Confirm merge, Confirm delete, Confirm ignore, Confirm archive and migration, deleted-entity Confirm delete, and deleted-entity Confirm keep.
- Kept measurement counts, backend record counts, units, relevant Entity IDs, proven interval counts/time spans and destructive warnings.
- Removed redundant prose such as repeated `Old Entity ID` / `New Entity ID` labels when the ID is already shown on its own line.
- Corrected the custom archive confirmation menu to use `back_to_custom`, matching the existing translation and `async_step_back_to_custom` handler. Back now returns to the Archive Entity ID input form; runtime verification is EH-029.
- Removed unused translation placeholders from the Repairs flow; the required `registry_entry_id` remains in deletion issue data and queued deletion requests.
- Audited Repairs translation keys. `deletion_review` and `deletion_failed` are valid dynamic step translations, not unused strings.
- Updated `strings.json` and `translations/en.json` together; they are byte-identical.
- No Orphanik or storage-identity GUID implementation is included.
- Home Assistant runtime validation of the 0.7.12 Repairs screens is pending (EH-028 and EH-029).

## Version 0.7.13 — consistent local timestamps in Repairs

**Scope:** User-facing date/time formatting only. No migration, ownership, InfluxDB query/write, Worker, Timeline, Journal, or Ledger behavior changed.

- Unified all Repairs timestamp displays through `_format_repairs_timestamp`.
- First seen / Last seen and deletion ownership range start / stop now use Home Assistant's configured local timezone.
- Display format is `YYYY-MM-DD HH:MM:SS TZ` (for example, `2026-11-08 22:44:24 CET`); fractional seconds are omitted.
- Invalid or unparsable timestamps display `Unavailable` instead of exposing a raw ISO/UTC value.
- Internal timestamps in the Timeline, Journal, Ledger, InfluxDB backend and machine-readable worker logs remain UTC.
- Static validation passed; Home Assistant runtime review is pending (EH-031).

## Important test-environment note

Some historical write tests used a production bucket rather than a disposable test bucket. The exact bucket and organization names are intentionally omitted. For any new write behavior, test first against a dedicated disposable bucket and only consider a production bucket after verification.

## Evidence files and references

The register was prepared from private runtime logs, journal/timeline snapshots, project audit notes and the user's test reports. Those evidence files are intentionally not included in this public repository because they may contain installation-specific identifiers and operational data.

## Adding test results

See [CONTRIBUTING — validation and test reporting](CONTRIBUTING.md#8-validation-and-test-reporting) for the entry format and evidence rules.

---

**Historical conclusion (0.7.13 period):** Version 0.7.7 remains the last runtime-validated migration baseline. Version 0.7.11's Repairs terminology and Rename historical data cleanup were visually reviewed by the user (partial coverage in EH-027). Version 0.7.12 shortens Repairs dialogs and corrects custom archive Back navigation. Version 0.7.13 unifies user-facing Repairs timestamps in the Home Assistant local timezone; runtime review is pending (EH-031). The migration Worker, Timeline, Journal, Ledger, backend write workflows and startup reconciliation remain unchanged. Orphanik and storage-identity protection are not implemented.

### 0.8.11 runtime checks (NOT TESTED)

- EH-047: Upgrade existing installation: Migrator and Orphanic devices contain seven and five entities respectively; unique IDs and existing Entity IDs remain unchanged, including disabled entities. Check fresh installation and Recreate entity IDs separately.
- EH-048: Configure renders three sections, connection summary and existing values; Submit saves only existing settings keys, retains other options; Manage Ignore List routes without saving other edits, Back restores current saved settings.
- EH-049: Clear from a leaf with empty or partial selection clears all cached records, issue disappears, count reaches zero at next poll, Ignore List and last scan survive restart, a new scan recreates findings; verify failed save and active scan rejection; no InfluxDB writes.

### 0.8.12

Implementation changes: see [CHANGELOG — 0.8.12](CHANGELOG.md).

HA runtime checks pending: native menu and ConstantSelector rendering, registry cleanup and ordinary deletion Repairs, counters and blocked sensor, partial clear persistence, blocked scan and recheck.

### 0.8.13 runtime checks (NOT TESTED)

Implementation changes: see [CHANGELOG — 0.8.13](CHANGELOG.md).

Verify the blocked status after pressing Scan, retention after gate clears, successful retry, all ten descriptions in entity Details, reason retention, shortened dialogs and conditional warning. User confirmed 0.8.12 five deletion Repairs and working Orphanic scan blocking/unblocking; this does not establish full migration regression coverage.

### 0.8.14 runtime checks (NOT TESTED)

Implementation changes: see [CHANGELOG — 0.8.14](CHANGELOG.md).

Test manual Clear Scan with active and ignored findings; restart and confirm persisted empty cache and retained Ignore List. Trigger rename, create, remove and metadata-only update. Trigger Clear Scan during database query and scan persistence; verify no stale Repair returns. Verify a fresh manual scan works after Migrator unblocks.

### 0.8.15 runtime checks (NOT TESTED)

Implementation changes: see [CHANGELOG — 0.8.15](CHANGELOG.md).

Check old Ignore List survives upgrade and restart; old Repair disappears; scan status not_scanned, Last scan and Orphaned entities unknown. Confirm zero after a successful empty scan, Clear Scan and rename reset, partial clear keeps valid timestamp, both wildcard Scope dialogs, and no scan-cache disk writes. Automated isolated tests cover storage migration, Ignore List writes and rollback, count projection, wildcard labels and generation races.

### 0.8.16 automated and runtime checks

Implementation changes: see [CHANGELOG — 0.8.16](CHANGELOG.md).

Manual upgrade: remove the previous integration directory before copying the new one; do not remove .storage files. Verify startup, persisted Journal/Timeline and Ignore List, all existing entity and device IDs, conflict/deletion Repairs, trace logging, Orphanic Scan/Clear Scan and Settings. Use a disposable history target for migration write tests.

### 0.8.17 runtime tests (partially user-verified)

Implementation changes: see [CHANGELOG — 0.8.17](CHANGELOG.md).

Upgrade with the user's existing unresolved restored-entity Repair still open. Verify it disappears, Orphanic unblocks if no other work exists, and all history remains. Restart again; no recurrence. Test Delete → Restore before/after issue publication, rapid Delete → Restore → Rename, repeated delete/restore of same registry ID, distinct registry IDs sharing an alias, stale confirmation, and approved queued/active decisions on disposable data only. Test both shared navigation flows, stale selections, Select All, Back, warnings, Ignore List and unchanged Scope labels.

User report, 2026-12-04: Existing restored-entity Repair disappeared after Core restart; live restoration also removed Deletion Repair. Orphanic scan results were invalidated on lifecycle changes. User subsequently reported all OK in the navigation/settings test discussion. Individual unreported edge cases and approved destructive-operation tests are not independently verified.

### 0.8.18 runtime checks (PARTIAL — user confirmed display)

- Open Settings → General: inherited notice first, compact multiline connection values in correct order, logging checkbox last. Check readability, no clipping and no editing in HA frontend.
- Submit with changed/unchanged settings; preserve unrelated options, migration delay and deletion Repair setting; no connection details persisted.
- Confirm absent linked connection is displayed honestly if applicable.
- Existing 0.8.17 regression tests remain applicable.

**Checkpoint verification, 2026-12-04:** [CI run 47330081970](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970) — static validation and native-ha-compatibility both completed successfully. User installed 0.8.18 and confirmed the General settings work and appear as a locked text field. Specific option-persistence, unavailable-connection and destructive-operation runtime edge cases are not independently confirmed. See the [development checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md).

### Ownership revision — Issue #2 (2026-12-04)

**USER-REPORTED FAILURE (0.8.18):** Delete counter.aaaa3 → Keep history → create counter.aaa → rename to counter.aaaa3; no conflict Repair appeared. Expected distinct registry identities; exact IDs, counts, time boundaries and trace evidence remain to be verified. Source inspection confirms incomplete target-window analysis and no ordinary Create analysis. The 0.9.x revision is unimplemented and untested. See the [historical ownership checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) for the full planned acceptance matrix and [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2). Milestones: [ROADMAP](ROADMAP.md).

### 0.8.19 — History synchronization and trace (test candidate)

- Automated isolated tests: shared history lock across callers, no overlap, release on exception, cancellation while waiting, repeated cancellation during real executor work, trace operation correlation, current revision checks and Worker dispatch coverage. See verification below for the exact CI run.
- Runtime **NOT TESTED**: rapid rename of a queued entity during a large queue; Delete/Restore and Repair preparation during active migration; reload during COPY/DELETE/metadata write; DB outage; startup reconciliation; Ready, Merge, conflict Delete, Archive, Ignore, deletion Keep/Delete and Orphanic regression. Use a disposable bucket and check exact source/target counts, owned intervals and persistent state.
- Trace acceptance: match operation IDs for LOCK ACQUIRED/RELEASED and Ledger APPEND/SKIP/ERROR; protected intervals must not overlap. Check cancellation while waiting and during executor writes, file rotation and diagnostic failures. The lock does not provide external-writer atomicity or new crash-recovery semantics.
- Issue #2 and the existing ownership behavior are unchanged; ownership revision remains deferred to 0.9.x.

**0.8.19 verification, 2026-12-04:** [CI run 47398687742](https://github.com/Combinatix/entity-history-migrator/actions/runs/47398687742): validate and native-ha-compatibility succeeded. Runtime trace confirms restart reconciliation, ordinary rename (15 verified intervals) and rapid consecutive rename to a new name (17 verified intervals, including intermediate history), followed by successful Orphanic scan. User also reports rename-back and deletion/migration tests; actual concurrent lock waiting has not yet been observed. No general production-history or crash-recovery guarantee.

### 0.8.20 — Runtime diagnostic Action (test candidate)

- Isolated checks: real shared helper, three synthetic tasks, exclusion and wait measurement, cancellation drains all participants, intentionally unprotected helper produces FAIL. Native HA compatibility: admin-service registration API, schema bounds and service cleanup. See verification below.
- Runtime acceptance: enable Trace logging, reload, run `entity_history_migrator.run_test` in Developer Tools → Actions with `test: lock_contention`. Expect PASS, matching lock acquisition/release, WAIT for contenders and no overlap; repeat with five tasks. Confirm no history or persistent metadata mutation caused by test, normal migration resumes, duplicate calls and invalid parameters rejected, disabled trace removes Action, unload during test drains participants. Do not run alongside intentional production work.
- This exercises the actual shared lock in HA Core, not concurrent real Registry Listener, Worker or Repairs database writes. Those runtime races and recovery cases remain separate tests.

**0.8.20 verification, 2026-12-04:** [CI run 47418082144](https://github.com/Combinatix/entity-history-migrator/actions/runs/47418082144): both jobs succeeded. HA runtime contention test PASS: 5/5 completed, peak active 1, holder 10s, four waits 10.001–10.003s, total 10.005s. Trace confirms four WAIT, five matching ACQUIRED/RELEASED, no overlap, all outcomes ok. This verifies the actual shared synchronization helper, not contention between real database operations.

### 0.8.21 — Runtime synchronization regression suite (test candidate)

- `run_test` with `test: all` runs contention, waiter cancellation, holder cancellation, exception, stress (200 operations), and repeated executor cancellation; each test can also run individually. PASS requires successful assertions, fresh probe entry where applicable, no overlapping critical sections, and executor drain before follower entry. No database or persistent metadata writes.
- CI scope: isolated regressions, quiet-mode check, native suite with a real executor, continuation after failure and busy-lock SKIP. See verification below.
- Runtime acceptance: enable Trace logging, run `test: all` while Migrator is idle, verify 6/6 PASS, no leaked lock, and later ordinary migration. Verify normal acquisition/release no longer spam the log, WAIT/CANCELLED and abnormal releases remain, and diagnostics retain detailed traces except stress summary. Reload during tests and real write races remain separate runtime tests.
- Future regression coverage: actual migrations (rename, rapid revisions, bulk, restore, conflict actions, recovery), Orphanic gate and scan, consistency/ownership checks and disposable-bucket integration scenarios. Doctor deferred; no new tests for ownership policy or real DB mutations in this build.

**0.8.21 verification:** CI [47423284892](https://github.com/Combinatix/entity-history-migrator/actions/runs/47423284892): both jobs PASS. User-provided runtime response: all 6 PASS, 0 FAIL/ERROR/SKIP, 10.011 s, stress 20 tasks / 200 operations / peak active 1, repeated executor cancellation drained before follower. Not a real database concurrency test.

### 0.8.22 — Pre-ownership cleanup (test candidate)

- Isolated tests: positive completion marker selection requires recorded deletion and complete decision; missing/pending evidence is not sufficient. Archive guard rejects Registry and State Machine claims. Native diagnostic suite checks fail-stop and busy-lock skip.
- Runtime acceptance pending: restart with completed Keep/Delete, unresolved and restored deletion events; check issues, recovery and no unnecessary history queries. Repeat `test: all`, ordinary rename and Orphanic scan. Measure startup duration before/after; CPU not measured. Check archived-ID race in disposable bucket. Journal indexing preserves persisted format; verify legacy and crash recovery. No complete DB write/recovery suite or proof of tag preservation.

**0.8.22 verification:** CI [47426467011](https://github.com/Combinatix/entity-history-migrator/actions/runs/47426467011): both jobs PASS. User-provided runtime suite: 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.018 s, 20 tasks / 200 operations, peak active 1. Two startup traces show three Restoration messages, no logged production lock acquisitions or Ledger writes; visible restoration-to-worker spans 1.379 s and 1.303 s. Earlier 0.8.20 span 4.607 s has a different start event, so not a comparable setup benchmark. STOP-to-START 30.692 s vs 30.592 s includes Core restart. No CPU measurement or direct confirmation of all Repairs/recovery cases.

### 0.8.23 — Lifecycle timing (test candidate)

- Isolated unload success/false-return trace tests and static setup ordering checks. See verification below.
- Runtime: with Trace logging enabled, run native HA Reload config entry Action for EHM while idle. Expect separator at setup, SETUP START/DONE and UNLOAD START/DONE with nonnegative monotonic durations, separate WORKER START/STOP; HA may stop background tasks outside the unload callback. No new diagnostic service. Run existing suite and verify normal startup. Callback timing does not measure total Core restart or CPU.

**0.8.23 verification, 2026-12-04:** [CI 47429614478](https://github.com/Combinatix/entity-history-migrator/actions/runs/47429614478): validate and native-ha-compatibility PASS. Runtime suite: 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.017 s.

| Timing | Result |
|---|---|
| Core restart setup | 3.054 s |
| Idle reload setup | 2.319 / 2.391 s (mean 2.355 s) |
| Unload callback | 0.002 s each |
| Unload start → setup done | 2.324 / 2.395 s |

Both reload traces: UNLOAD START → UNLOAD DONE → WORKER STOP → SETUP START → three Restoration messages → WORKER START → SETUP DONE. No errors apart from deliberate diagnostic exception/cancellation. Worker stops outside the unload callback in these observations; busy/failure ordering unverified.

Not measured: CPU, exact DB query counts, full Repairs acceptance. The 0.8.20 restoration-to-worker span (4.607 s) is not a comparable setup measurement. Recovery, real DB concurrency, archive races, full Orphanic and ownership tests remain open. See [handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md).


### 0.9.0 — Lifecycle tracking (test candidate)

- Isolated and native checks execute five production Timeline diagnostics: lifecycle, identity reuse, baseline, intervals and persistence. The injected JSON round-trip store is in memory; no production Registry, persistent store or InfluxDB changes. CI results are recorded separately by commit; no HA runtime PASS claimed.
- **Runtime acceptance — NOT TESTED:** run Developer Action `entity_history_migrator.run_test` with `test: all` while idle and Trace logging enabled; expect 11/11 PASS. Existing six synchronization invariants remain required.
- **Runtime acceptance — NOT TESTED:** use disposable data to verify actual initial batch, Create/Rename/Delete/Restore with reused alias, duplicate-free reload/restart, changes during startup, missed rename/delete observation boundaries, and migration/deletion scope. History predating a new baseline and uncertain closed intervals must remain untouched. Existing legacy Journal/Timeline/Ledger rows must remain readable and pending approvals must not be silently expanded. Verify Orphanic gate and ordinary migration regressions. Back up metadata; no reset authorized.
- Full foreign/unknown conflict detection, legacy ownership decisions and recovery policy remain open (#2, #6–#11); test suite does not establish real concurrent DB safety.

**0.9.0 verification — 2026-12-05:** exact source commit [64b0739](https://github.com/Combinatix/entity-history-migrator/commit/64b073929a677bbc433942e3e185f5e38415b660), [CI 47574440062](https://github.com/Combinatix/entity-history-migrator/actions/runs/47574440062): validate and native-ha-compatibility PASS. User-provided runtime response and TraceLog, UTC; private target and registry identifiers omitted. InfluxDB backup and Hyper-V checkpoint confirmed by user before deployment.

| Scenario | Status | Evidence |
|---|---|---|
| First startup | **PASS** | 612 new Baseline events in one batch; SETUP 2.612 s; Worker START and three prior restoration traces. |
| Developer Action all | **PASS** | 11/11, 0 FAIL/ERROR/SKIP, 10.013 s; contention 10 s / two tasks, stress 200 ops peak one; five isolated Timeline routines PASS. |
| Native reload | **PASS** | SETUP 2.286 s, UNLOAD 0.001 s; no new Baseline trace; three prior restoration traces. No full storage comparison. |
| Live lifecycle and automatic migration | **PASS** | Create at 22:29:07, Rename at 22:30:59, same Registry identity; one window, 20 records / four measurements; count-verified COPY/DELETE, WRITE DONE. Write span ~115 ms. |
| Live Delete and Restore | **PASS** | Delete at 22:34:06, second interval 35 records; Restore at 22:35:27 with the same Registry identity and last alias; corresponding Deletion Repair closed. No independent proof of all stored values/tags. |
| Offline Rename | **PASS (0.9.0 scope)** | Unload 22:36:51, reconciliation 22:37:12, estimated boundary; SETUP 2.201 s. Two earlier intervals (20 + 35 records; 11 measurements) migrated, count verification passed; interval from Restore to reconciliation omitted. Known pre-unload portion (~84 s) was also omitted; this limitation motivates 0.9.1. Independent DB inspection of omitted records not supplied. |

Remaining 0.9.0 scenarios: live identity reuse, offline Delete, real startup capture races, independent DB point/tag equality, destructive decisions, full Orphanic regression. Prior observations do not constitute release acceptance.

### 0.9.1 — Monitoring coverage (test candidate)

**Verification — 2026-12-06 (local date; trace timestamps 2026-12-05 UTC):** exact source [1e7e304](https://github.com/Combinatix/entity-history-migrator/commit/1e7e304410a98fd765a54b334ea35eaea0a2d016), [CI 47580740796](https://github.com/Combinatix/entity-history-migrator/actions/runs/47580740796): validate and native-ha-compatibility PASS. Sanitized summary of user-provided trace, diagnostic response, Store contents and DB export; no private identifiers or raw exports committed.

| Scenario | Status | Result / evidence |
|---|---|---|
| Setup and Developer Action | **PASS** | SETUP 3.130 s, MONITORING START, Worker start, four existing restoration notices. All 15 diagnostics PASS, zero failures/errors/skips, 10.014 s; 200 stress operations, peak lock concurrency 1. Monitoring tests used isolated stores, including zero Timeline heartbeat writes and two injected storage failures. |
| Persistent heartbeat | **PASS (reported Store evidence)** | Matching session, running true, last_seen 23:17:56.076712 UTC after startup at 23:15:52.962910; confirms watermark advanced. Actual Timeline file modification time was not independently checked. |
| Clean reload | **PASS** | Unload 0.006 s, clean stop 23:19:38.270358, new session starts 23:19:38.283589 (13.231 ms gap); SETUP 2.244 s, no extra Baseline trace. |
| Offline Rename | **PASS (Known scope)** | Fresh counter, clean disable/enable, estimated Rename. Known interval 41.008432 s; 20 records (4 measurements) copied and source deletion count-verified. Both endpoint aliases reported Unknown for the 45.537045 s gap, action deferred; no gap write in trace. Source CSV confirms three retained gap measurements; complete independent target export/point equality not supplied. |
| Orphanic after offline Rename | **PASS (reported count)** | Scan found 15 remaining source records (3 measurements, 5 fields each), consistent with retained source CSV. No full inventory regression established. |

Remaining NOT TESTED: unchanged alias across reload and later Rename, offline Delete/Restore, real abrupt stop and recovery in isolated HA, live storage failure and capture/shutdown races, full baseline/upgrade boundary regression, full target point/tag equality, destructive decisions and recovery. No forced production crash. Unknown candidates remain deferred in 0.9.1; no new Conflict Repair or ownership transfer. Test the planned unit-scoped operations and conflict policy in a disposable bucket before activation. Isolated/native diagnostics do not prove actual HA disk or InfluxDB write safety.

### 0.9.2 — Clean-start and archive acceptance criteria

- Isolated Ledger archive: exact point content, timestamp and all tags/fields preserved, unrelated measurements unchanged, archive-name collision suffix, empty source no-op, copy/verification failure leaves source intact, removal failure retains verified archive; refuse active writes and storage mismatch. No production execution before backup and explicit owner approval.
- Clean metadata start with existing HA configuration and measurement history: remove only the three agreed active stores after verified archive; preserve Ignore List and archive; new Baselines and monitoring session, no automatic migration or imported ownership, no stale EHM issues. Reject mixed/old formats and incomplete reset safely. Compare representative unrelated history before/after.
- New-format persistence and normal reload/crash recovery: no duplicate Baselines or sessions, retained approved plans and pending decisions, exact Known/Unknown scope, failed writes remain visible. Run focused isolated/native checks and runtime diagnostics. Separate a clean metadata start from a full integration installation; the latter also requires config flow and device/unique ID verification.

### 0.9.2-dev.1 — Runtime archive evidence (2026-12-06)

- Source commit [d5f0eeb](https://github.com/Combinatix/entity-history-migrator/commit/d5f0eeb358656ce71329a4d2331d38d9c1d8768d), [CI](https://github.com/Combinatix/entity-history-migrator/actions/runs/47697621352): static validation and native HA compatibility both PASS.
- **PASS — Action response:** the owner supplied a read-only preview reporting 1,045 Ledger records, available dated destination and `source_unchanged: true`, followed by execution reporting 1,045 archived records, `status: archived` and `source_empty: true`. The Action verifies exact source/archive point equality and empty source. No independent full-bucket comparison was supplied; the evidence is the Action response, not a separate audit.
- **PASS — user confirmed:** after disabling EHM, the owner confirmed backup/reset preparations and removal of the three active metadata stores; the Ignore List is to be retained. No raw metadata, database target name or runtime entity identifiers are committed.
- Subsequent 0.9.2 runtime evidence is recorded below. Independent archive and unrelated-history comparison remains NOT TESTED.

### 0.9.2 — Runtime regression evidence (2026-12-06)

Exact installed source: [c9381cc](https://github.com/Combinatix/entity-history-migrator/commit/c9381ccc79f80795d2711bd1bff56b8757dfa483), branch `feature/ownership-0.9.0`. [CI run 47700585799](https://github.com/Combinatix/entity-history-migrator/actions/runs/47700585799): both validate and native-ha-compatibility completed successfully. Evidence supplied by the owner in the development chat: diagnostic Action response, UTC trace excerpts, Grafana display/export and Orphanic scan/Ignore trace. Entity aliases A–D below are sanitized names for a single newly created test Counter in the existing private bucket, not a disposable bucket. No raw runtime logs, identifiers or exports are retained in Git.

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| ST-017 | Static/isolated validation and native HA compatibility | 0.9.2 | **PASS — static** | Both CI jobs successful for the exact source commit above; native HA compatibility is not production runtime evidence. |
| EH-047 | Clean metadata initialization | 0.9.2 | **PASS** | 20:58:19 UTC: 704 Baselines at one snapshot timestamp; new monitoring session, Worker started, setup 0.021 s. Existing configuration retained. Full installation and independent preservation audit not tested. |
| EH-048 | All 15 runtime diagnostic Action tests | 0.9.2 | **PASS** | 20:59:29–39 UTC: 15/15 passed, zero failed/skipped/errors, 10.012 s. Six synchronization, five Timeline and four Monitoring checks. Lock stress 200 operations, peak active 1; executor drained before follower; heartbeat made zero Timeline writes. Isolated storage/monitoring fixtures, not a real crash during a database write. |
| EH-049 | Idle reload following clean initialization | 0.9.2 | **PASS** | 21:00:16 UTC: unload 0.005 s, setup 0.012 s, clean stop and distinct new monitoring session; observed coverage gap 9.806 ms; no repeated Baseline in trace. |
| EH-050 | New Counter A → B | 0.9.2 | **PASS** | Create 21:03:49, Rename 21:04:33 UTC; one Known interval, 11 HA state measurements / 66 field records, zero unknown target records in checked scope. Observed and ready Ledger entries, COPY/DELETE verified, WRITE DONE 21:05:16. Analysis 0.018 s, write elapsed from trace 0.112 s. Owner confirmed Grafana displayed history after refresh; export supplied. |
| EH-051 | Repeated Rename B → C | 0.9.2 | **PASS** | 21:13:22–21:14:07 UTC: two separate logical intervals resolved to physical B; 66 records each, 132 total / 22 state measurements, both COPY/DELETE verifications and ready Ledger entries succeeded. Analysis 0.041 s, write 0.197 s. |
| EH-052 | Delete C → Keep → Restore same identity | 0.9.2 | **PASS** | Delete 21:15:38 UTC, zero-length deleted marker; third observed segment with 66 records. Keep decision 21:15:47, pending and complete markers with 198 records and three deleted_kept segments of 66 each. Restore 21:16:00 UTC used same Registry Entry ID; deletion Repair closed. No history delete requested. |
| EH-053 | Rename C → D after Restore | 0.9.2 | **PASS** | 21:17:35–21:18:17 UTC: four Known intervals (A, B, C before Delete, C after Restore), 66 records each, 264 total / 44 state measurements. The 22.440155 s Delete–Restore gap excluded from all write scopes. All four COPY/DELETE checks and ready Ledger entries succeeded. Analysis 0.079 s, write 0.437 s. |
| EH-054 | Reload with populated metadata | 0.9.2 | **PASS** | 21:20:30 UTC: unload 0.005 s, setup 0.021 s, clean stop and distinct new session, coverage gap 10.509 ms. No repeated Baseline or setup failure in supplied trace. No extended post-reload trace or additional migration after this reload supplied. |
| EH-055 | Orphanic Scan and retained Ignore List | 0.9.2 | **PASS** | 21:22:26–37 UTC: scan 11.302 s, 520 physical IDs, 119 orphans including 116 ignored. Two subsequent Ignore operations accepted the remaining 2 + 1 findings. Existing Ignore List survived the clean start; independent inventory comparison, post-ignore rescan and persistence of newly added entries after another reload not verified. |

**Acceptance:** selected runtime regressions passed; no regression observed in the supplied scenarios. COPY/DELETE verification establishes field-record counts in the reviewed windows, not full point equality (timestamps, values, fields, additional tags and collision behavior; Issue #5). No pre-baseline Rename test was performed; the owner deferred it until the new policy is implemented. No real destructive deletion decision, conflict resolution, offline lifecycle scenario, interrupted-write recovery, malformed/mixed-store startup or separate full installation test was performed in 0.9.2. No independent audit of the archived Ledger or unrelated production history. Full ownership policy and remaining infrastructure are still pending; see ROADMAP and Developer Guide. This is not a public release or authorization for further production write tests.

### 0.9.3 — Ownership Infrastructure runtime evidence (2026-12-06)

- Static/native test scope: instance Ledger naming, fresh initialization and marker verification, rejection of missing marker with local metadata or existing audit rows with empty Timeline, exact physical alias query, no restricted COPY tag list, moved/removed/competing Ledger claims, stable gap/scope IDs and Journal roundtrip, Merge adoption plan metadata, existing diagnostics and restoration/lock/Repairs regressions. CI outcome must be verified for the exact build commit.
- Installed integration source: [337a20b](https://github.com/Combinatix/entity-history-migrator/commit/337a20b834197cdfccc8c48b1c39d1e81506916f). Runtime evidence from private trace excerpts, user confirmation, a two-series CSV export and the four EHM stores; identifiers and raw artifacts intentionally excluded. Times below are UTC except where stated. These were test counters in the private production bucket, not an isolated test bucket. No general production-history write acceptance is implied.

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| ST-018 | Static/isolated and native compatibility of original test candidate | 0.9.3 | **PARTIAL** | [CI 47707695719](https://github.com/Combinatix/entity-history-migrator/actions/runs/47707695719): validate PASS; native-ha-compatibility FAIL at obsolete `flux._LEDGER_MEASUREMENT` assertion in `test_imports_and_identity`. Earlier native marker/lookup/COPY-query checks passed. Initial source commit also had a stale history-lock-count assertion, corrected before this run. Preserve both failures as test regressions. |
| ST-019 | Native Ledger identity test correction | 0.9.3 | **PASS — static** | Test-only [d5e4656](https://github.com/Combinatix/entity-history-migrator/commit/d5e465653a0494af0e92a4d16631a2fdb9dba298) replaces obsolete constant assertion with the instance prefix assertion; existing synthetic two-ID and marker tests remain. [CI 47712602797](https://github.com/Combinatix/entity-history-migrator/actions/runs/47712602797) completed: validate and native-ha-compatibility both PASS. Integration source unchanged. |
| EH-056 | Clean start and instance Ledger initialization | 0.9.3 | **PASS** | Setup 22:07:56, 705 Baselines, LEDGER INITIALIZED, Monitoring and Worker started; setup 45 ms. Owner confirmed the instance-specific measurement and initialization record in Grafana. No comprehensive old/other Ledger or pre-baseline data comparison. |
| EH-057 | Reload and existing Ledger marker verification | 0.9.3 | **PASS** | 22:14:43, clean stop/start, LEDGER VERIFIED, no duplicate Baselines, gap 20.444 ms; setup 19 ms. Second enable at 22:25:10 also verified marker. Independent post-reload marker count was not explicitly reported. |
| EH-058 | Runtime diagnostics, all 15 tests | 0.9.3 | **PASS** | Owner-provided Action result 15/15, zero failures/errors/skips, 10.023 s. Contention 10.002 s wait, peak active 1; stress 20 tasks/200 operations, peak active 1. Cancellation, executor drain, isolated Timeline and Monitoring all passed. |
| EH-059 | Rename with no source and Rename with Known history | 0.9.3 | **PASS** | 22:18:21–22:19:48: first counter no_source, two empty Known windows. Another counter renamed; one empty window and one Ready window with 30 field-records / 5 HA measurements. COPY and source DELETE count verification passed; Ledger ready audit appended. |
| EH-060 | Explicit Delete history after Registry Delete | 0.9.3 | **PASS** | 22:19:32–22:19:58: separate counter, deleted marker and two tracked baseline windows, 0 + 10 records. Delete decision pending, removed windows with zero remaining, completion marker with 10 records. Trace confirms completion; independent database content comparison not performed. |
| EH-061 | Disable/Enable during counter activity, then Rename | 0.9.3 | **PASS** | Monitoring stopped 22:24:47.597353 and restarted 22:25:10.669310, gap 23.071957 s. Rename 22:27:53.021265: four Known windows (one empty, 30 + 252 + 486 records), two deferred Unknown candidates. All three COPY/DELETE count verifications passed, total 768 field-records / 128 HA measurements, write duration about 324 ms. CSV after migration has 317 rows: 12 under old ID and 305 under new ID. Values 97–108 remain at old ID within the gap (23:24:48–23:25:10 CET); new ID jumps from 96 at 23:24:46 CET to 109 at 23:25:12 CET. This is a monitored Rename after a gap with an unchanged alias during the outage, not an offline Rename. CSV second precision cannot establish nanosecond or all-tag/field equality. |
| EH-062 | Persistent metadata inspection after gap test | 0.9.3 | **PASS** | Four private stores inspected: Timeline 714 facts (705 Baselines, three Renames, one Delete, three monitoring starts, two clean stops); Monitoring active session matches final start. Journal v3 three entries (no_source, completed 30, completed 768), zero deletion requests, three unchecked gap scopes for two gaps. Two 20.444 ms candidates share gap ID and have distinct scope IDs; one 23.071957 s candidate; all Unknown with no owner, null count and empty units. No duplicate scope for the repeated analysis. Orphanic store retains 119 ignored IDs; no full before/after list comparison. This verifies persisted metadata, not checked-state evaluation or new Repairs. |

- **Remaining runtime checks:** full installation/upgrade, missing-marker failure in live HA, exact single-marker count after reload, untouched old/other-instance Ledger and pre-baseline data, offline Rename/Delete/Restore, Keep/Restore and populated reload after writes in this build. Earlier 0.9.2 lifecycle regressions remain historical evidence, not repeated 0.9.3 tests. No new conflict detection, ownership transfer or checked transition is implemented.
- **NOT TESTED — live:** [Issue #5](https://github.com/Combinatix/entity-history-migrator/issues/5), run `python scripts/test_influxdb_copy.py --confirm-disposable-bucket` in the same dependency environment as native HA compatibility checks. Supply `EHM_TEST_URL`, `EHM_TEST_ORG`, `EHM_TEST_BUCKET` (an empty, isolated bucket with prefix `ehm_test_`), `EHM_TEST_TOKEN`; optional `EHM_TEST_VERIFY_SSL` defaults to true. Use a token scoped to the disposable bucket. Test writes only its synthetic fixtures, then verifies complete field-record identity (including nanosecond timestamps, additional tags, field values/types, measurements), idempotent COPY, and bounded DELETE after successful equality checks. Unrelated samples must remain. No automatic bucket deletion; clean up the test bucket manually. Do not run against production.
- **Limitations:** current Worker still checks counts rather than full content and does not guarantee atomicity or safe collision recovery. Real Merge, conflict Delete, archive, foreign-owner transfers and interrupted-write recovery remain unverified. Missing expected marker with local facts fails setup; detailed mismatch/recovery UI and detection of multiple buckets or clones sharing the same HA instance ID are not implemented. Existing deletion/Orphanic storage identity is unchanged. No general upgrade/release acceptance is claimed.


### 0.9.4-dev.1 — Segment Ledger acceptance (2026-12-08)

| Scenario | Status | Expected evidence |
|---|---|---|
| Segment model and existing isolated regressions | NOT TESTED | CI result for the exact build source |
| Whole-segment Rename, repeat, Archive/Delete/Keep and interrupted Worker/deletion operations | NOT TESTED | Production-function tests using a fake backend; fail closed on missing copy verification and protected overlap |
| Native HA dependency compatibility | NOT TESTED | CI result for the exact build source |
| Disposable InfluxDB 2.7 COPY/DELETE and Ledger persistence | NOT TESTED | Exact fixture point content and unrelated records unchanged; marker, revision, owner/alias lookup, retry idempotency |
| Actual HA runtime, clean installation, reload, crash and populated bucket regression | NOT TESTED | Owner-controlled isolated HA/InfluxDB environment; no production writes |

A successful fixture test does not prove all real-world points or all external-writer/recovery combinations. Native Reset Repair, storage-generation mismatch handling and full per-operation content verification remain open. No old-format conversion.

#### Initial CI results and DELETE boundary correction

- [CI 48183368731](https://github.com/Combinatix/entity-history-migrator/actions/runs/48183368731) and [CI 48183721379](https://github.com/Combinatix/entity-history-migrator/actions/runs/48183721379): static/isolated and native HA compatibility checks passed; InfluxDB OSS 2.7.12 exact COPY and retry passed for 12 field records. Bounded DELETE failed full-fixture equality; packaging was skipped. Actual Ledger roundtrip was not reached. These failures are retained as regression evidence.
- Root-cause correction: the [2.7.12 HTTP handler](https://github.com/influxdata/influxdb/blob/v2.7.12/http/delete_handler.go#L289-L304) forwards RFC3339Nano stop unchanged to the [inclusive storage range](https://github.com/influxdata/influxdb/blob/v2.7.12/storage/engine.go#L334-L352). Translate EHM's half-open interval to an inclusive DELETE by subtracting exactly one nanosecond from stop. Preserve nanosecond precision and explicit offsets. Extend the fixture to cover start-1ns, start, stop-1ns, stop and stop+1ns. Verification of this correction and the Ledger roundtrip remains pending for the corrected commit.


## 0.9.4-dev.2 — Schema and reset acceptance

- 0.9.4-dev.1 CI [48184333395](https://github.com/Combinatix/entity-history-migrator/actions/runs/48184333395): all three jobs passed, including disposable InfluxDB exact COPY/DELETE and Ledger persistence. Runtime owner report 2026-12-09 10:22 local: startup rejected legacy Journal at `async_load()` with `ValueError: Invalid or legacy EHM Journal; clean-start metadata required`. No Reset Repair existed in dev.1. This verifies rejection only; no physical history comparison was supplied.
- 0.9.4-dev.2 automated acceptance: isolated version/scope, missing/future/pending/stale guards, backup failure, failed-setup flow, verified local backup/reset; disposable InfluxDB legacy marker, annotated CSV, incomplete operation guard, exact Ledger deletion preserving other records/instance, clean recreation. CI result pending at source commit.
- Runtime NOT TESTED: install over the retained old metadata, confirm startup blocks and Repair is visible, open/cancel without changes, review reset scope/versions and backup directory, confirm only after independent DB backup, check backup files, verify unaffected Orphanic Ignore List and history, verify clean initialization/reload and restart. Test future/incomplete cases separately in an isolated environment.


### 0.9.4-dev.2 — Runtime evidence (2026-12-09)

Owner-reported test-counter activity in the private HA/InfluxDB environment. Raw traces and production identifiers are intentionally excluded. Times are UTC. No general production-history acceptance is implied.

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---|---|---|
| ST-020 | Exact source CI and packaging | 0.9.4-dev.2 | **PASS** | [CI 48273151952](https://github.com/Combinatix/entity-history-migrator/actions/runs/48273151952), source `1abf03ca5fcd38b1f3440988b1986eb3c9eba092`: all three jobs successful, including native HA, isolated metadata reset and disposable InfluxDB regression. |
| EH-063 | Incompatible metadata Reset Repair | 0.9.4-dev.2 | **PASS (selected)** | Owner confirmed scope preview and backup/reset after independent backup; setup at 10:16:56 initialized Ledger, 711 Baselines, Monitoring and Worker. Full independent before/after comparison and cancel/future-schema runtime cases not verified. |
| EH-064 | Runtime diagnostics and restart | 0.9.4-dev.2 | **PASS** | 15/15 diagnostics passed; restart 10:26:18 verified existing Ledger and recovered monitoring stop. No new baseline reported. |
| EH-065 | Rename, repeated Rename, Rename back | 0.9.4-dev.2 | **PASS** | 10:30–11:19: first move 30 field records; second 85; return to original alias 115 across three segments, revisions 4/3/2. Count-verification and completion markers; owner confirmed history in Grafana. |
| EH-066 | Registry Delete with Delete history | 0.9.4-dev.2 | **PASS (trace)** | 10:33:49: six tracked field records, deletion intent, terminal segment revision 2 with zero records, completion marker. Unknown data retention not independently compared. |
| EH-067 | Keep, Restore and multiple rapid Renames | 0.9.4-dev.2 | **PASS** | 11:22–11:32: Keep completed with 170 field records, same registry identity restored without new Repair. Three rapid renames collapsed to final analysis; seven segments moved, 270 field records, final revisions 5/4/3/2/2/2/2. Deletion gap excluded. Owner confirmed history in Grafana. |
| EH-068 | Monitoring Gap followed by Rename | 0.9.4-dev.2 | **PASS (selected)** | 11:35–11:38: 24.664 s gap deferred, two new Known segments (10 and 25 field records), nine segments moved with 305 field records, WRITE DONE. Orphanic found former alias. Exact remaining gap contents not independently compared. |
| EH-069 | Orphanic scan, Ignore/Remove Ignore and Clear Scan | 0.9.4-dev.2 | **PASS** | 11:43–11:52: 538 physical IDs, 126 orphans, ignored 119→120→117→116 including bulk removal. Clear Scan during scan discarded result. |
| EH-070 | Conflict detection and Repair initialization | 0.9.4-dev.2 | **FAIL (UI)** | 11:58–11:59: Keep on one test counter, rename another to its former alias; overlapping window with five source and five target field records correctly reports conflict, merge_allowed=False. Opening Repair fails HTTP 500; traceback in `_physical_quantity_label` at `unit_classes = unit_classes(unit)` (UnboundLocalError). No WRITE START in supplied trace. Archive/Delete decisions and disabled Merge menu not runtime verified. |

### 0.9.4-dev.3 — Conflict Repair hotfix acceptance

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---|---|---|
| ST-021 | Native-dependency unit label and conflict menu regression | 0.9.4-dev.3 | **PASS** | Corrected test expectations for ambiguous HA temperature units; [CI 48301708117](https://github.com/Combinatix/entity-history-migrator/actions/runs/48301708117), source `d7bfc64090c33775a664e26f92f82246b5060395`: all three jobs passed, including disposable InfluxDB and [ZIP artifact](https://github.com/Combinatix/entity-history-migrator/actions/runs/48301708117/artifacts/16284941303). Native regression uses isolated HA interfaces. |
| EH-071 | Upgrade without schema reset and reopen existing conflict Repair | 0.9.4-dev.3 | **PASS** | 2026-12-09 13:09 UTC: existing Ledger VERIFIED, Monitoring recovered and restarted, Worker started. Owner screenshot confirms existing conflict opens without HTTP 500, with Delete/Rename historical data/Ignore and Merge disabled. Archive confirmation displays five source and five target field records and the chosen unused archive alias. |
| EH-072 | Archive of a tracked foreign target segment | 0.9.4-dev.3 | **FAIL (workflow); PASS (protective rejection)** | 2026-12-09 13:12:50 UTC: owner approved Archive + migration of overlapping histories belonging to two different Registry Entry IDs (five field records each, one tracked normal segment per owner, identical interval). Worker rejected the plan with `ValueError: Write intersects a protected Ledger segment`. No WRITE START, migration_started or physical COPY/DELETE is present in the supplied operation trace; source inspection confirms the guard runs before the start marker and physical writes. Independent before/after database content verification not supplied. |
| EH-073 | Conflict Delete for tracked foreign history; Archive/Delete for untracked target history | 0.9.4-dev.3 | **NOT TESTED** | Shared write-plan guard also applies to Delete; rejection of a tracked foreign segment is expected from source inspection, not runtime evidence. Untracked target Archive/Delete and archive Ignore List behavior remain unverified in live HA. |

Runtime recovery from an interrupted write and full per-operation content equality remain unverified. No new ownership policy is activated.

- Initial dev.3 [CI 48298239656](https://github.com/Combinatix/entity-history-migrator/actions/runs/48298239656): static validation passed; native suite failed in ST-021 at the temperature-label assertion; packaging skipped. The fallback-state and count assertions preceding it passed. HA 2026.11.0 registers both TemperatureConverter and TemperatureDeltaConverter for °C/°F/K. Correct the test expectations to retain both classes; no integration source changes. The full corrected CI and runtime Repair test remain pending.

#### EH-072 — Root cause and deferred resolution

The existing target history had been deliberately retained through a successful Keep decision after Registry Delete. A different existing counter was then renamed to that alias. The dev.2 analysis found an overlapping window, correctly detected a conflict, but counted all target records in that window as `unknown_target_records` despite the target's existing Ledger owner. The dev.3 UI hotfix allowed confirmation but did not change this analysis.

At the tested source, `worker.py::_run_analysis` indexes Ledger rows only for the renaming identity and counts target records without resolving their effective ownership. `_async_build_write_plan` allows only the approved source UUID and the allocated conflict UUID, not the existing foreign UUID. `migrator/ledger.py::assert_exclusive_scope` resolves effective physical claims and rejects the overlap with the foreign segment. This happens before operation-start evidence and any history writes. The Journal records a failed write; no automatic retry is authorized. The protective rejection is correct, not a reason to bypass the guard or relabel foreign history as Unknown.

Defer support to the already agreed 0.9.5 Ownership Analysis and conflict workflow ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)). Explicitly resolve current target ownership, preserve segment UUIDs and bounds, approve complete segment scopes, preserve known provenance on Archive, record verified Delete as a terminal revision, protect own/live history, and reanalyze after resolving target history before subsequent migration. Include safe handling of the existing failed approval in the design; do not silently reuse it as approval for a different scope. Retest both tracked foreign and untracked targets, whole-segment boundaries, no unintended writes, and relevant recovery. No new code or schema changes authorized by this test record. See [Developer Guide](docs/DEVELOPER_GUIDE.md#095--ownership-analysis-and-decision-rules).

### 0.9.4-dev.3 — Source review (2026-12-09)

[Review and simplification proposals](docs/REVIEW_0.9.4-dev.3_2026-12-09.md) records static findings, including stale state transitions, failed-decision recovery, incomplete reset evidence pairing, unused parameters and duplication. This is source inspection and lexical call screening, not a new CI or runtime result. The proposed regressions remain NOT TESTED. Existing EH-072 and all previous runtime evidence remain unchanged.


### 0.9.4-dev.4 — Refactoring and recovery safety acceptance

Owner-approved 2026-12-09. No schema reset is required when upgrading valid dev.3 metadata. Preserve the existing failed foreign-target conflict and previous runtime evidence. No general production-history acceptance.

| Scenario | Status at source commit | Evidence / expected result |
|---|---|---|
| Exact source static/native/InfluxDB CI | NOT TESTED | All three jobs, exact content fixture and package must pass. |
| Journal staged publication, stale Ready, repeated cancellation, failed save and invalid analysis gap | NOT TESTED | New isolated tests in scripts/test_timeline.py. A save is drained under the lock; failed save blocks subsequent changes, invalid plan does not publish. |
| Journal actual-envelope readback and native signatures | NOT TESTED | scripts/test_refactoring.py verifies stale envelope rejection, backend method parameters and analysis binding; not a full HA Store fault-injection test. |
| Stale unstarted Delete review and failed Keep | NOT TESTED | Isolated native Worker tests verify unstarted review only after absent operation/decision evidence, interrupted approval retained and failed Keep issue recreated. |
| Reset marker identity | NOT TESTED | Native-dependency tests reject mismatched owner/operation, duplicate and orphan intent markers and conflicting deletion decisions. |
| Batched Ledger lookup | NOT TESTED | Native query assertions, fake backend and disposable InfluxDB complete-revision lookup. No production query benchmark yet. |
| HA upgrade and repeated runtime regressions | NOT TESTED | Restart without metadata reset; repeat Rename/back, Keep/Delete/Restore, gap, Orphanic and untracked target Archive/Delete. Verify data, segment revisions, current Repair behavior and protection of tracked foreign segments. |
| Obsolete interrupted migration | NOT TESTED | Deterministic missing/unfinished Ledger evidence now fails closed rather than retrying. Full recovery/re-review of obsolete partial migrations is still not implemented. |

Full per-operation content equality, safe recovery across lifecycle changes, malformed metadata scenarios beyond the new tests, and exact target ownership resolution remain open. No schema changes and no release approval.


### 0.9.4-dev.4 — Runtime evidence, 2026-12-09

Installed source `1e62c94baa26a645ecb1399dd4b75f717deb0c89`; [CI 48321089044](https://github.com/Combinatix/entity-history-migrator/actions/runs/48321089044) passed all three jobs. Runtime results below refer to that artifact, not subsequent timing/logging changes. Private identifiers omitted. The earlier acceptance matrix records the original pre-test plan.

| ID | Scenario | Version | Status | Result / evidence |
|---|---|---|---|---|
| ST-022 | Static, native HA and disposable InfluxDB regression/package | 0.9.4-dev.4 | **PASS** | Installed source CI above; includes staged Journal, native envelope/contract, deletion review, reset marker and batch lookup regressions. |
| EH-074 | Upgrade existing metadata | 0.9.4-dev.4 | **PASS** | 19:23 UTC: Ledger verified, monitoring recovered, Worker started without schema reset. |
| EH-075 | Initial and repeated Rename | 0.9.4-dev.4 | **PASS** | 19:40–19:42 UTC: first 20 records, then 60 across two segments; same UUID revisions advance, COPY/DELETE verified. |
| EH-076 | Delete + Keep + Restore with pending Rename | 0.9.4-dev.4 | **PASS** | 19:46–19:47 UTC: pending rename did not write before deletion, Keep completed, same Registry identity restored. Independent Grafana check found 90 records under the former alias and 30 under the restored alias. |
| EH-077 | Reunify known history, then rename back | 0.9.4-dev.4 | **PASS** | Five segments / 140 records, then six / 165; revisions advanced and COPY/DELETE verified in trace. No independent post-migration content comparison. |
| EH-078 | Explicit deletion of known history | 0.9.4-dev.4 | **PASS** | 55 records, terminal deleted revision with zero remaining count, intent and completion evidence; trace verification only. |
| EH-079 | Rapid repeated Rename and reload gaps | 0.9.4-dev.4 | **PASS** | Only latest revision analyzed and written; ten segments, 350 records. Unknown intervals deferred. |
| EH-080 | HA restart and integration reload monitoring | 0.9.4-dev.4 | **PASS (conservative recovery); limitation** | Restart recovered last heartbeat, conservative gap 74.812 s, later migration 390 records across 12 segments. Reload recorded clean stop/start with 32.235 ms gap. HA shutdown does not call clean monitoring stop; future refactor agreed. |
| EH-081 | Orphanic blocked after failed migration | 0.9.4-dev.4 | **FAIL (recovery UX)** | Failed migration without Repair blocks scan, Issue #9. A new rename to unused alias completed two owned segments / 10 records and cleared blocker; this is not recovery of a partially executed write. |
| EH-082 | Non-overlapping target history | 0.9.4-dev.4 | **FAIL (known limitation)** | 20:46 UTC: target had 115 older records outside analyzed window, no conflict Repair, 30 owned records migrated automatically. Full-history detection deferred to 0.9.5, Issue #2. |
| EH-083 | Separate owned and unrelated history on rename back | 0.9.4-dev.4 | **PASS** | 20:49 UTC: migrated 60 owned records (30+5+25) in three segments, 31 ms monitoring gap deferred. Owner confirmed Orphanic still found exactly the original 115 unrelated records. |
| EH-084 | Ignore List add/remove | 0.9.4-dev.4 | **PASS — user confirmed** | 20:53 UTC: remove-ignore triggers scan, 542 physical IDs, 129 orphans, 117 ignored; scan took 11.761 s. |
| EH-085 | Clear Scan and rescan | 0.9.4-dev.4 | **PASS** | 20:57–21:01 UTC: clear cache of 129 items; rescan again finds 129 orphans, 117 ignored. |
| EH-086 | Clear selected and rescan | 0.9.4-dev.4 | **PASS** | 21:02 UTC: clear 11 active items, one with 115 records remains; owner confirms all 12 active items return on rescan. |
| EH-087 | Reload, Ignore List persistence and scan | 0.9.4-dev.4 | **PASS — user confirmed** | 117 ignored entries retained, cache empty and status not_scanned; after scan 12 active items in Repairs. |
| EH-088 | Registry Rename invalidates Orphanic cache | 0.9.4-dev.4 | **PASS** | EH-082 trace includes CLEAR SCAN source=Migrator count=129 before the Registry lifecycle change. |
| EH-089 | Untracked overlapping target Archive/Delete and interrupted-write recovery | 0.9.4-dev.4 | **NOT TESTED** | No safe runtime fixture exercised these paths. Do not equate unrelated non-overlapping history preservation with conflict resolution. |
| ST-023 | Timing and trace wording follow-up | 0.9.4-dev.4 | **PASS (CI)** | Source `87c3ef8bccb2035942d857a37fceedf5fada71ae`, [CI 48404014118](https://github.com/Combinatix/entity-history-migrator/actions/runs/48404014118) successful. 1-second inter-job delay and cleared_records wording not installed during above runtime tests. |
| ST-024 | Exact milestone package | 0.9.4 | **PASS** | Source `a03728795b3692cf21d34cccbe2aa3edefcfe73d`, [CI 48406397941](https://github.com/Combinatix/entity-history-migrator/actions/runs/48406397941), all three jobs successful. |

The milestone does not claim general production safety. Count-based runtime checks are not exact-content comparisons. Merge remains disabled; full target resolution, actionable failed-migration recovery, interrupted-write recovery across lifecycle changes and archive Ignore List registration remain open.


### 0.9.4 — Final package runtime acceptance

- EH-090: upgrade PASS, 2026-12-09 21:18 UTC, existing Ledger verified, no reset, setup 0.703 s; Worker poll 5 s and inter-job delay 1 s confirmed. Conservative monitoring gap about 63.5 s; clean HA shutdown remains open.
- ST-025: runtime diagnostic Action PASS, 15/15, 10.013 s, 5 contention tasks, 200 stress operations, peak active 1, no failures or skips. Timeline and Monitoring use isolated stores, not real disk verification.

### 0.9.4.1 — Orphanic diagnostic service build

ST-026: PASS. Exact source `e29f600d426d3486c6e6b40bd32a1643c5bb3209`, [CI 48411805724](https://github.com/Combinatix/entity-history-migrator/actions/runs/48411805724), all three jobs successful. Native version ordering and selector parity passed. Owner-confirmed upgrade on 2026-12-09 21:45 UTC: existing Ledger verified, setup 0.634 s, no reset, 5-second poll and 1-second inter-job delay. Runtime diagnostic Action PASS, 23/23, 10.030 s, zero failures/errors/skips; peak active 1, 200 stress operations, two Ignore List save exceptions rolled back, five duplicate scan requests rejected, two invalidated scans discarded. Both admission and publication blocking passed. Four-component manifest version accepted by the installed HA. The conservative monitoring gap was about 67.2 s; clean HA shutdown remains open. Isolated manager tests do not establish physical storage durability, real DB availability or native Repair UI behavior.

### 0.9.4.2 — Diagnostic architecture refactoring

ST-027: CI PASS on exact source `63a38d1bf427f3491c14e5789742b35cf348595e`, [CI 48634476492](https://github.com/Combinatix/entity-history-migrator/actions/runs/48634476492); live installation not confirmed. Verify all 23 former routines in CI (1 retained runtime contention probe and 22 CI-only routines), static Timeline/Monitoring extraction, selector/schema parity, rejection of former runtime routine names, failure reporting, busy-lock skip, admin registration/unload and exact package. No simulated test fixtures in the install ZIP. Runtime acceptance: upgrade without reset; execute test: all and expect 1/1 PASS with the actual shared lock, five tasks, peak active 1, and no history/metadata writes. Check ordinary integration operation and Orphanic availability afterwards. This is diagnostic refactoring, not full migration safety acceptance.

### 0.9.4.3 — Automated end-to-end diagnostics

ST-028: **PASS — CI** ([Validate #166](https://github.com/Combinatix/entity-history-migrator/actions/runs/48639254828), source commit [`24324dc`](https://github.com/Combinatix/entity-history-migrator/commit/24324dcd4bfe83cfa6e8b5eb05d92a1359cde679)); **PASS — live HA E2E (14/14)** for the scenarios below. CI checks selector/schema parity, explicit write confirmation, scope coverage, shared diagnostic admission/unload and existing regressions. Real-installation test plan: independent database backup, idle Migrator, loaded Counter integration and configured InfluxDB recording generated counter.ehm_test_* aliases. Enable Trace logging. Run entity_history_migrator.run_e2e with test: migration_rename and confirm_test_writes: true first. Verify exact field-record preservation (timestamps, tags, field types/values, multiplicity), Ledger revisions, old alias empty and cleanup through verified deletion. Then run individual remaining scenarios or all. Each test reports PASS/FAIL/SKIP/ERROR; all stops after the first non-PASS. No arbitrary entity IDs accepted. Failed fixtures and audit evidence remain; do not blindly delete them. The real live scenarios are not executed in CI.

- migration_rename
- migration_repeated_rename
- migration_rename_back
- migration_rapid_rename
- migration_delete
- migration_keep
- migration_restore
- migration_restore_rename
- orphanic_scan
- orphanic_ignore
- orphanic_clear
- orphanic_clear_selected
- orphanic_restore
- orphanic_invalidation

#### 0.9.4.3 — Runtime E2E evidence (2026-12-10)

- Source revision: `24324dcd4bfe83cfa6e8b5eb05d92a1359cde679`, feature branch `feature/ownership-0.9.0`. Validate #166 completed successfully. HA Trace confirms setup of 0.9.4.3, active Ledger verification and Worker start at 20:34:59–20:35:00 UTC.
- Smoke test: `run_e2e`, `test: migration_rename`, run ID `f3f98f20c458`, 20:38:03–20:38:24 UTC; **1/1 PASS**, 21.078 s, cleanup verified. The Worker copied and verified 36 field records, verified source deletion, and the E2E test verified 42 target records (including new live records). Cleanup verified both Ledger segments and removal of fixture history.
- Full suite: `test: all`, run ID `c5826a8953d4`, 20:39:17–20:47:21 UTC; **14/14 PASS**, 0 failed, 0 skipped, 0 errors, 484.030 s. All 16 fixtures had verified cleanup (48 allocated alias IDs); the audit metadata is intentionally retained.
- Evidence: owner-supplied HA Action responses and 804-line Trace log, independently checked for per-test PASS, allocation/cleanup pairing counts, and error/retry indicators. The full run contains 16 ALLOCATE and 16 CLEANUP VERIFIED events, 8 MIGRATION VERIFIED and 26 DECISION VERIFIED events. All logged Timeline attempts in the supplied trace are attempt 1; no explicit error, failure or retry entry was found. Raw private log and identifiers are not committed.

| Scenario | Result | Fixtures | Cleanup | Elapsed (s) |
|---|---|---:|---|---:|
| migration_rename | PASS | 1 | verified | 15.806 |
| migration_repeated_rename | PASS | 1 | verified | 36.409 |
| migration_rename_back | PASS | 1 | verified | 54.734 |
| migration_rapid_rename | PASS | 1 | verified | 19.170 |
| migration_delete | PASS | 1 | verified | 6.376 |
| migration_keep | PASS | 1 | verified | 12.736 |
| migration_restore | PASS | 1 | verified | 12.683 |
| migration_restore_rename | PASS | 1 | verified | 24.691 |
| orphanic_scan | PASS | 1 | verified | 39.387 |
| orphanic_ignore | PASS | 1 | verified | 47.428 |
| orphanic_clear | PASS | 1 | verified | 49.968 |
| orphanic_clear_selected | PASS | 2 | verified | 64.103 |
| orphanic_restore | PASS | 1 | verified | 49.984 |
| orphanic_invalidation | PASS | 2 | verified | 50.551 |
| **Total** | **14/14 PASS** | **16** | **verified** | **484.030** |

**Acceptance scope:** the current automated live E2E regression suite passed on the owner's HA/InfluxDB environment. It exercises real Counter lifecycle events, ordinary Worker/approval paths, exact field-record comparisons (not only counts), Ledger segment state, cleanup and read-only Orphanic behavior. These are test-harness assertions and Trace evidence, not an independent full database export comparison. They do not prove the native Repairs UI, arbitrary production histories, all conflict/foreign-target operations, Merge (disabled), Orphanic history deletion (not implemented), restart/crash recovery, or complete database safety. Existing open issues and limitations remain unchanged. No public release or main merge is implied.

### 0.9.5 — Standalone ownership analysis

ST-029: **NOT TESTED at source commit.** Native CI exercises the actual analysis with a read-only backend, including empty history, exact nanoseconds, pre-baseline, monitoring gaps, open intervals, alias reuse, multiple identities, Ledger ownership transfer, historical physical/original claims, archive/deleted state, competing claims, Restore and error propagation. Check standardized fields, non-overlap, complete counts, preserved whole-segment bounds, Action schema and diagnostic admission. The disposable InfluxDB fixture checks exact bounds, field counts, units, current Ledger revision and unchanged full database content before/after analysis. Verify actual CI result before installation.

Runtime acceptance: upgrade from 0.9.4.3 without resetting compatible metadata; enable Trace logging and run the administrator Action `entity_history_migrator.analyze_ownership` from Developer Tools → Actions. Use an existing registered Entity ID (reference inferred), then an old physical alias with an explicit reference Registry Entry ID. Check Known/Foreign/Unknown, no-history response, exact time boundaries, counts and whole Ledger segment IDs/revisions against actual data and lifecycle evidence. Verify no history, Ledger, Journal or Repair mutations and repeat the existing E2E regression suite. No writes are authorized by the analysis. It is not connected to automatic migration, Create/Restore admission, decision policy or conflict resolution yet.

ST-029 follow-up (2026-12-10): exact-source CI #169 passed, including packaging, native HA and disposable InfluxDB checks ([run](https://github.com/Combinatix/entity-history-migrator/actions/runs/48654219964), commit `24301e6`). The owner supplied a real-instance analysis response for a repeatedly renamed test Counter: 15 non-overlapping scopes, 405 field records total (12 Ledger-backed Known segments / 390 records, two untracked Known intervals / 10 records, one Unknown interval / five records, no Foreign intervals). The response included Ledger revisions 2–7. This confirms successful Action execution and the observed response shape; independent comparison with raw history/Timeline, the reason for the Unknown interval, mutation verification and broader runtime cases remain pending.

### 0.9.5.1 — Shared history segment model

ST-030: **NOT TESTED at source commit.** Extend CI checks for a common HistorySegment key set across Ledger resolution and Ownership Analysis, preserved origin/owner/provenance, unchanged serialized evidence, explicit nulls for unavailable observations and independent recorded versus actual counts (including mismatched counts). Keep revision validation, overlap protection, interrupted operations and all prior regressions. Confirm actual CI before installation. Repeat the same real-instance Action and compare physical scope/counts, classification and Ledger identities with 0.9.5. Verify an untracked entity and an archived/deleted or foreign case; repeat the 14 live E2E tests before accepting the refactor. No reset of valid metadata and no new write policy.


ST-030 follow-up (2026-12-10): exact-source CI #170 completed successfully, including native HA, disposable InfluxDB and package ([run](https://github.com/Combinatix/entity-history-migrator/actions/runs/48656766992), commit `8a6442a`). The owner supplied a real-instance response with 16 scopes and 410 field records: 12 Ledger-backed Known segments / 390 records, two untracked Known scopes / 10 records, two Unknown scopes / 10 records. The 12 prior Ledger identities/revisions, bounds and counts were preserved in the compared responses. The cause of the extra Unknown data was not independently verified; broader acceptance remains pending.

### 0.9.5.2 — Ownership analysis consolidation groundwork

ST-031: **NOT TESTED at source commit.** Extend native tests for empty monitoring gaps, nonempty gaps, repeated empty sessions, Delete/Restore, competing lifecycle facts, historical Ledger exclusions, persisted segment boundaries, unchanged total count/units and no additional count query for consolidation. Verify metadata-only registration of a fresh Known segment, retry identity, rejection of Unknown/Foreign, stale counts and conflicting prior Ledger evidence. Exercise extracted recovery checks and exact nanosecond snapshot validation. Keep all existing static/native/disposable-backend regression suites. Confirm CI and package before installation; compare live analysis output and rerun the 14 E2E checks. No schema reset, no new automatic write path, and no new destructive live diagnostic. Batch count queries remain deferred.


ST-031 follow-up (2026-12-10): exact-source CI #171 passed, including native HA, disposable InfluxDB and package ([run](https://github.com/Combinatix/entity-history-migrator/actions/runs/48661985844), commit `5cb57bc`). The owner supplied a real-instance Counter response with 16 scopes and 410 field records, and a temperature sensor response with ten untracked scopes and 491,815 records (19,835 Known, 471,935 pre-baseline Unknown and 45 Unknown in four monitoring gaps). The latter took approximately 1.5 s by owner estimate; no precise timer was available. No empty-gap join was demonstrated by these responses. The owner subsequently chose to preserve the original interval boundaries and discontinue gap consolidation for compatibility. Live full E2E and independent raw-data verification remain pending.

### 0.9.5.3 — Ownership interval compatibility

ST-032: **NOT TESTED at source commit.** Compare complete closed Known scopes against legacy closed ownership intervals, preserve empty gap boundaries and omit empty scopes, preserve exact Ledger timestamp strings, bound open coverage by monitoring observation, use first physical record for pre-baseline and last + 1 ns for unbounded Unknown tail, and retain counts/non-overlap/ownership exclusions. Verify diagnostic timing and logical read count on empty and populated histories. Legacy write-plan admission must accept equivalent timestamp formats but reject even a one-nanosecond scope change. Run static, native and disposable InfluxDB regressions and package. Repeat installed read-only Action on a long-lived sensor and a repeated-Rename Counter; compare boundaries/counts and record timing. No metadata reset, new automatic OA path or new destructive diagnostic. Full installed E2E remains separate.


ST-032 follow-up: exact-source CI #172 completed successfully ([run](https://github.com/Combinatix/entity-history-migrator/actions/runs/48667670668), commit `05b25e7`). Installed read-only responses showed 16 scopes and 410 field records in the Counter (12 Ledger segments, all actual counts equal recorded counts), with 39 logical reads and 0.277 s elapsed. The long-lived sensor showed 25 scopes and 491,955 field records, including the unchanged 471,935 pre-baseline records, with 41 logical reads and 2.595 s elapsed. Full live migration through OA remains untested.

### 0.9.5.4 — Ownership analysis compatibility consolidation

ST-033: **NOT TESTED at source commit.** Compare OA against the actual legacy Worker analysis and Delete reader using identical fixtures: full closed interval identity, zero-count source with target data, retained empty Ledger snapshots, field vs distinct measurement counts, exact stored bounds and units. Exercise completely empty aliases, closed and open Known intervals, empty archives, terminal exclusion, count failures and read-only behavior. Run existing static/native/disposable-backend regression suites and package. Repeat installed read-only diagnostic; no automatic OA path or schema change in this build. Monitoring-gap optimization is deferred.


ST-033 follow-up (2026-12-11): exact-source CI #173 passed all three jobs ([run](https://github.com/Combinatix/entity-history-migrator/actions/runs/48672697097), commit `40d67aa`). Owner-supplied installed Counter diagnostic: 18 scopes (12 Ledger, three untracked Known including one empty closed interval, three Unknown), 415 field records and 83 measurements, 62 logical reads, 0.417 s. All 12 Ledger counts matched actual queried counts. Temperature sensor diagnostic: 26 scopes (20 Known, six Unknown), 492,245 field records and 98,449 measurements, 69 logical reads, 3.180 s. All observed field counts were five per measurement; 471,935 pre-baseline records unchanged. Selected runtime observations pass; independent full-history verification and integrated OA migration/deletion remain pending.

### 0.9.5.5 — Independent ownership diagnostic verification

ST-034: **NOT TESTED at source commit.** Compare an independent full-alias count before and after OA against the sum of returned field counts. Test equal counts, empty history, undercount, overcount, database growth/shrinkage and read failure. Verify full alias counts in disposable InfluxDB against raw fixture records including multiple fields/units, exact boundary timestamps, unrelated aliases and zero-record aliases. Preserve existing OA timing/read counters separately from the two diagnostic count reads. Repeat installed read-only Action for Counter and long-lived sensor; require stable equal totals for PASS. Count agreement is not proof of correct ownership or identical point content. No automatic OA integration or metadata changes.


ST-034 follow-up (2026-12-11): exact-source CI [#174](https://github.com/Combinatix/entity-history-migrator/actions/runs/48674500576) at commit `2b7bda0` completed all three jobs successfully. Installed read-only diagnostics on a repeated-Rename Counter and long-lived temperature sensor both returned PASS with stable full-alias field counts (420 and 492,350 respectively), zero differences, 19/27 segments, 84/98,470 measurements, 65/72 OA logical reads and 0.471446/3.366713 s elapsed. Counter's 12 effective Ledger counts matched actual queried counts. See [architecture checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) for the complete sanitized observations and limitations. These results validate aggregate counts in those observations, not the automatic decision/write paths or ownership correctness. The monolithic OA approach is discontinued; evidence is retained, not relabeled as failed tests.

### 0.9.5.6 — Baseline restoration and stabilization

ST-035: **NOT TESTED at source commit.** Restore the exact installed 0.9.4.3 source and active regression scripts (runtime commit `24324dcd4bfe83cfa6e8b5eb05d92a1359cde679`, identical integration/test files at documentation commit `012da18a8a96f474a17f131d4c2d53bf736f35c5`) except the integration version. Verify exact Git blob identity for all other integration files, scripts and workflow. Compare required schema constants; verify no storage-format change and no new ownership behavior. Retain the existing lock probe, 14 E2E scenarios, static/native/disposable-bucket CI and exact package validation. No monolithic OA Action or dependent tests in active source; reference their historical implementation and results in ST-029–034. No new OA design, conflict policy or timestamp fix in this build.

Installed acceptance: after independent backup, confirm idle/no interrupted jobs; replace integration files and reload/restart as appropriate. Confirm setup, correct version, Ledger verification, existing metadata and Ignore List retained. Run the existing `run_test` lock probe, `run_e2e` migration_rename smoke, then `run_e2e` all with explicit test-write authorization only in the approved test environment. Require 14/14 PASS and verified cleanup of generated fixtures; compare with the 0.9.4.3 baseline. Record actual CI, setup and installed results separately. No reset expected for valid compatible stores; stop for unexpected admission/recovery failures. The old 0.9.4.3 conflict and recovery limitations remain; tests do not establish production acceptance.


ST-035 follow-up — observed 2026-12-11; documented 2026-12-14:

| Check | Result | Evidence |
|---|---|---|
| Source restoration | PASS | Exact Git blob comparison with runtime reference `24324dc`: only `const.py` and `manifest.json` differ within integration, scripts and CI workflow; version constants only. Required persistent schema versions unchanged. |
| CI | PASS | [#178](https://github.com/Combinatix/entity-history-migrator/actions/runs/48751722327), exact source [c7d7045](https://github.com/Combinatix/entity-history-migrator/commit/c7d7045578b255ab22d09e9d189fdd38bb3941da); validate, native-ha-compatibility and package all successful. |
| Installed setup | PASS | Owner reported installation; private TraceLog shows two SETUP DONE records for 0.9.5.6 at 12:00:37 and 12:02:28 UTC. |
| Live lock contention | PASS | Owner-provided Action response, run `a248d6f13876`, 1/1; two completed contenders, peak active 1, 10 s hold, 10.001 s waiter time, no errors; elapsed 10.004 s. |
| Live E2E all | PASS | Private TraceLog run `556e092029dc`, 12:12:21.147677–12:19:48.497193 UTC (447.350 s wall interval), 14/14 PASS; sixteen distinct fixture cleanup verifications. |
| Frontend response for full E2E | Accepted limitation | Owner reported `Failed to perform the action entity_history_migrator.run_e2e. undefined` after several minutes. Server-side trace continued and ended DONE PASS passed=14/14. Timeout/transport failure suspected, not independently established. The owner explicitly decided to leave the diagnostic implementation unchanged and use TraceLog to verify long runs. Do not interpret the stale lock-test response as the E2E response. |

| E2E scenario | Result | Elapsed (s) |
|---|---|---:|
| `migration_rename` | PASS | 15.332 |
| `migration_repeated_rename` | PASS | 26.570 |
| `migration_rename_back` | PASS | 39.585 |
| `migration_rapid_rename` | PASS | 14.144 |
| `migration_delete` | PASS | 6.356 |
| `migration_keep` | PASS | 12.692 |
| `migration_restore` | PASS | 12.733 |
| `migration_restore_rename` | PASS | 19.652 |
| `orphanic_scan` | PASS | 39.374 |
| `orphanic_ignore` | PASS | 46.720 |
| `orphanic_clear` | PASS | 49.449 |
| `orphanic_clear_selected` | PASS | 59.450 |
| `orphanic_restore` | PASS | 48.473 |
| `orphanic_invalidation` | PASS | 56.816 |

The full suite includes the rename smoke scenario; a separate standalone smoke invocation, independent backup confirmation, and a complete before/after comparison of retained production metadata and Ignore List were not separately evidenced in this report. Native Repair UI confirmation, tracked foreign conflict resolution, actual Orphanic deletion, cross-generation/bucket identity mismatch, and full interrupted-write/crash recovery remain outside these acceptance results. The owner accepted 0.9.5.6 as the starting point for the new OA design. No release, reset or new build is implied. Private raw logs and fixture identities are not committed.


### 0.9.5.7 — Single integration version source

ST-036: **NOT TESTED at source commit.** Static validation executes the production `const.py` with its HA Platform dependency stubbed and requires VERSION to equal the repository manifest. It also executes an unchanged copy against two different temporary manifests and requires both values to follow the changed manifest. Native HA compatibility imports the real module, verifies equality with its neighboring manifest and retains native four-component version ordering and diagnostic Action selector tests. Run existing CI regressions and package the exact validated source; the workflow and all existing E2E scenarios are unchanged. No schema or history-write change. Installed acceptance: confirm HA displays 0.9.5.7, TraceLog SETUP DONE reports the same version, and a diagnostic export reports 0.9.5.7. Reuse the existing read-only lock probe if desired. Do not claim a new installed E2E pass from the earlier 0.9.5.6 evidence. No automatic reset or new live write test is required by this change.

### 0.9.5.8 — Migrator architecture refactoring

ST-037: **NOT TESTED at source commit.** Preserve all existing static, isolated, native HA and disposable InfluxDB tests, adapting references to the moved orchestration. The write-plan and physical segment execution bodies remain unchanged. The shared claim guards move to helpers; the manager retains the existing reload-stable lifetime lock, shared history lock, retry/priority rules and failure handling. Isolated recovery tests cover an interrupted source DELETE, ambiguous unverified COPY, deletion intent with remaining data, completed operation replay, approved conflict Delete/Archive and deletion Repair recovery. Additional manager dispatch and interruption assertions are required to establish orchestration equivalence. Exact-source CI/package and installed acceptance must be recorded separately. Installed acceptance: startup/reload, existing read-only lock probe, all fourteen E2E scenarios in a disposable bucket, and controlled interruption/restart scenarios (analysis, verified COPY, DELETE before Ledger commit, Ledger completion before Journal completion, Archive, deletion Repair and reload during write). Do not interrupt or perform destructive tests on production history. No schema change or reset required for compatible metadata.

ST-037 — **CI PASS and installed evidence (2026-12-14):** exact source `deef7e5d7ea4f3dee6e24e23517c1cc3b0d8a3a9`, [Validate #181](https://github.com/Combinatix/entity-history-migrator/actions/runs/49392917639): static, native HA, disposable InfluxDB and package all passed. Owner-provided installed trace confirms Ledger verification, monitoring recovery, Worker startup and SETUP DONE (1.429 s); lock probe PASS (2/2, peak active 1, second wait 10.002 s). Owner-provided E2E terminal trace confirms DONE PASS 14/14, including fixture cleanup per scenario contract. Frontend Action response timed out while server-side execution completed. The bucket's independent backup and production isolation were not established by this evidence; no destructive test is authorized by this record. Controlled installed interruption/restart remains untested.

### 0.9.5.9 — Component interface refactoring

ST-038: **PENDING at source commit.** Retain all existing isolated, native HA and disposable InfluxDB regression scenarios. Extend tests for enum string serialization and original-format Journal reload, invalid/unsupported Repair decisions, mismatched and unsupported Worker instructions without execution, unchanged migration claims and recovery for all active legacy operation values, disabled Merge, explicit Keep/Delete dispatch, shared ownership exception on invalid and deleted lifecycle, and distinct engine logger names with unchanged TraceLog. Preserve the existing Journal status constants, metadata schemas, operation IDs, approved plans and locks. Invalid persisted deletion decisions block Journal load without reset; invalid interrupted migration instructions retain the existing failed recovery outcome. Exact-source CI/package and installed evidence must be recorded separately. Installed acceptance: upgrade without reset; startup, lock probe, selected native Repair and E2E scenarios on an independently backed-up disposable environment. Controlled interruption/restart still requires separate owner-approved isolated testing. No new ownership workflow, logger-level setting or diagnostic Action.

ST-038 — **CI PASS and installed evidence (2026-12-14 UTC).**

Exact validated source: `8cbd8869214690e2856e0902621741c8a551a04f`, [Validate #183](https://github.com/Combinatix/entity-history-migrator/actions/runs/49407371915). All three jobs completed successfully. Static validation compiled 33 Python files and passed isolated restoration, synchronization, segment/approval/recovery and Timeline tests. Native HA regression explicitly passed the shared decision/instruction, serialized compatibility, fail-closed execution and ownership exception tests, as well as dispatch, cancellation, logger identity and disabled Merge checks. Intentional synthetic exceptions in the native test log are expected negative-path evidence, not CI failures. Disposable InfluxDB 2.7 passed exact COPY/idempotent retry (20 field records), bounded DELETE/unrelated fixture preservation, Ledger persistence and reset safety. Packaging checked out the exact validated source; [artifact 0.9.5.9](https://github.com/Combinatix/entity-history-migrator/actions/runs/49407371915/artifacts/16817076051), artifact SHA-256 `6719786795a257e08cd0398053250694b5e9c6ba627412ff62aacfbf6b0f81c4`. Non-blocking packaging warning: upload-artifact@v4 uses the deprecated Node.js 20 target and ran on Node.js 24.

Owner-provided installed results (not independent access to the installed HA or database):

| Check | Result | Evidence |
|---|---|---|
| Setup/reload and existing metadata | PASS | 0.9.5.9 unload, clean monitoring stop, Worker stop, Ledger verified, monitoring start, Worker start, setup done in 0.981 s |
| Live lock contention | PASS | 2/2 tasks; peak active 1; second wait 10.002 s; total Action 10.004 s |
| migration_rename | PASS | 15.612 s; cleanup verified |
| migration_delete | PASS | 7.377 s; cleanup verified |
| migration_keep | PASS | 17.806 s; cleanup verified |
| migration_restore | PASS | 13.758 s; cleanup verified |
| migration_restore_rename | PASS | 21.712 s; cleanup verified |

Five selected E2E scenarios passed; do not describe them as a new full 14/14 run. The nine other scenarios (three rename variants and six Orphanic cases) retain earlier 0.9.5.8 runtime evidence only. E2E uses the normal durable approval API, not native conflict Repair dialog confirmation. Actual Delete/Archive/Ignore conflict Repairs, native deletion Repair confirmation, installed controlled interruption/restart and independent pre/post comparison of unrelated production data remain unverified for this build. The owner did not provide independent backup/bucket-isolation confirmation for these results. No destructive test, reset, release or source change is authorized by this evidence. See [checkpoint](./docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.9_2026-12-14.md) for audit and next steps.

### 0.9.5.10 — E2E diagnostics refactoring

ST-039: **PENDING at source commit.** Native isolated regression verifies seven group values, UI/schema parity, complete nonduplicated membership of all fourteen original scenarios, exact ordered dispatch for each group and All, independent scenario instances, individual cleanup evidence and aggregate counts. Exercise fail-stop with FAIL, SKIP and ERROR, retained fixture aliases, cancellation propagation/trace, explicit boolean confirmation, rejection of unknown/former single-scenario selector values, shared diagnostic admission and unload. Actual scenario implementations and fixture safety guards remain unchanged; CI mocks their execution for runner checks. Retain all other static/native/disposable InfluxDB regression tests. Installed acceptance: confirm 0.9.5.10 setup without reset and seven groups plus All in Developer Tools → Actions; use a backed-up disposable bucket and explicit confirmation. Run groups separately, verify fourteen individual results and cleanup, and record any frontend timeout and actual server-side terminal trace separately. No assumption that grouped elapsed time is below the frontend limit; All remains potentially long. No new asynchronous response API. Do not start another run until completion is established.

ST-039 — **CI PASS and installed evidence (2026-12-15 UTC).** Exact source `7313b69491a21889a5c66611de0b9bc9a42077c0`, [Validate #185](https://github.com/Combinatix/entity-history-migrator/actions/runs/49619576098): static, native HA, disposable InfluxDB and package all passed. Native log explicitly confirms seven E2E groups, all 14 scenarios, fail-stop/cancellation, schema, exact half-open coverage and shared admission/unload. [Exact-source artifact](https://github.com/Combinatix/entity-history-migrator/actions/runs/49619576098/artifacts/16915744749), SHA-256 `ac746522f53f1f8541d3b48b78eb860b1147a216b16c96f458e955e80612d380`.

Owner-provided Action responses and full TraceLog confirm setup 0.9.5.10 in 1.637 s, existing Ledger verification, recovered monitoring and Worker startup. All seven separately invoked groups returned PASS:

| Group | Scenarios passed | Elapsed (s) |
|---|---:|---:|
| migrator.rename | 4/4 | 95.164 |
| migrator.delete | 2/2 | 21.126 |
| migrator.restore | 2/2 | 35.450 |
| orphanic.scan | 2/2 | 97.246 |
| orphanic.ignore | 1/1 | 52.963 |
| orphanic.clear | 2/2 | 114.739 |
| orphanic.restore | 1/1 | 56.618 |
| Total | 14/14 | 473.306 |

All fourteen individual results report cleanup_verified true; sixteen distinct fixture cleanup verifications in TraceLog. Seven terminal DONE PASS lines agree with the responses, zero failures, skips or errors. No frontend timeout reported for these group calls. All selector dispatch is covered in isolated CI but not separately invoked in this installation; long runs may still time out. No new live lock probe, native conflict Repair confirmation, controlled crash/restart or independent backup/bucket-isolation and unrelated-history comparison evidenced. No private raw logs or fixture identifiers committed. Grouped diagnostic acceptance passed for the observed installation; not a public release or blanket data-safety proof.

### 0.9.5.11 — Independent Worker refactoring

ST-040: **PENDING at source commit.** Retain static/native/disposable-backend regression coverage and all fourteen live E2E scenarios. Exercise independent Worker/Manager tasks, approved write order, analysis admission with eligible or active writes, non-executable and obsolete revisions, shared history lock, independent reload-stable lifetime locks, cancellation and unload drain, and existing deletion review/failed/approved decision outcomes. No changes to the physical write plan or ownership algorithm. Existing simulated interrupted-operation and stale-claim tests remain required. Installed acceptance requires setup/reload, existing lock probe and seven E2E groups with explicit approval in a backed-up disposable environment. Controlled interruption of real writes and actual native Repair confirmation remain separately approved tests; no production destructive tests. Record exact-source CI and installed evidence separately.

### 0.9.5.12 — E2E performance optimization

ST-041: **PENDING at source commit.** Retain all fourteen scenarios, seven groups and All, independent fixtures, exact snapshots, durable approval, scope checks, fail-stop and cleanup. Verify fixture-only settling versus ordinary and retry work, separate Rapid Rename delay, temporary timing scope reset after success/failure/cancellation, existing independent Worker regression and unchanged Lock diagnostic. During E2E, idle polling is 100 ms; ordinary jobs retain their normal inter-job and settling delays. Outside E2E all configured timing is unchanged. Record the full suite's total and per-group wall time, scan wait times and failures under comparable conditions; target <=118.327 s relative to 0.9.5.10's 473.306 s seven-group total. Full inventory scans and recording latency may prevent that target; do not omit assertions or report unmeasured speedup. No live destructive test performed as part of this source build. ST-040 installed acceptance remains pending; exact-source CI #189 passed for 0.9.5.11 and the owner reported a successful lock probe after installation, but independent Worker E2E acceptance was not completed before this optimization.

ST-041 follow-up (2026-12-15): exact-source CI [#190](https://github.com/Combinatix/entity-history-migrator/actions/runs/49665618082) at `c6a82e1` passed all three jobs. Installed TraceLog confirms version 0.9.5.12 and independent Manager/Worker start. Lock probe PASS (2/2 participants, peak_active=1, second wait 10.012 s). Rename group FAIL after 28.515 s: Rename PASS 4.131 s, Repeated Rename PASS 11.112 s, Rename Back FAIL 13.272 s before third rename (Source history changed before rename), Rapid Rename SKIP. Both previous migrations of the failed fixture passed the full-snapshot check. After the second migration the fixture had 78 records; the next five generated states were accepted at 93 records, versus 108 expected from the earlier observed six fields per state. The trace lacks individual field differences; partial asynchronous ingestion is a supported hypothesis, not a confirmed root cause or proof of engine correctness. Failed fixture retained; no cleanup authorized. Other installed groups and the <=118.327 s total target remain unverified.

### 0.9.5.13 — E2E recording synchronization

ST-042: **PENDING at source commit.** Test complete native event field expectations against partial, delayed, incorrect-value and incorrect-timestamp observations. Require all expected fields (measurement, exact timestamp, field, type, value and multiplicity) before freezing a baseline, without weakening full snapshot tag/content comparisons. Exercise the existing fail-stop/cancellation, allocation, approval, scope, Ledger and cleanup regressions. For Rapid Rename retain consecutive Registry events and temporarily hold only that allocated identity's analysis until intermediate recording is visible; verify the first revision is superseded and final migration preserves its history. Linked HA InfluxDB event converter must be available; unsupported conversion or recording precision fails/skips rather than inventing a baseline. No live destructive test during build. Installed acceptance: backup/disposable target, verify version and lock probe, run Rename group first, then remaining groups; record total timing and retain any failed fixture. No schema reset or automatic cleanup of the 0.9.5.12 failed fixture.

ST-042 follow-up (2026-12-16): **CI PASS; installed grouped E2E PASS 14/14; performance target NOT MET.** Exact source `a61562e0`, [CI #191](https://github.com/Combinatix/entity-history-migrator/actions/runs/49667646396), all three jobs successful. Verified complete 909-line TraceLog and seven service responses: 16 fixture cleanups, 48 allocated aliases, 8 completed migrations, 14 COPY/source DELETE segment verifications, no recorded failure/error tokens. Rename Back now verifies 108 source records and 114 target records including the new state. Rapid Rename preserves the recorded intermediate alias. Total 347.603 s versus 473.306 s in ST-039 (26.6% reduction); 17 scan waits 220.059 s, actual scan intervals 219.142 s, 38 recording waits 69.370 s. The remaining 58.174 s is not individually profiled. Do not remove assertions or shorten polling further merely to meet the time target. The unchanged installed run_test/Lock was not repeated for this version; prior probe and current CI lock tests are separate evidence. Installed grouped evidence supports the independent Worker design in this descendant, not a separate full 0.9.5.11 or 0.9.5.12 acceptance. No independent post-run unrelated-history verification, backup/bucket-isolation confirmation, native Repair UI confirmation, real conflict resolution, controlled interruption/restart or monolithic All-selector run. The previously failed fixture remains outside this run's cleanup evidence. See [audit checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.13_2026-12-16.md) for complete timings, source findings (failure/cancellation releases Rapid Rename hold, converter/precision dependency, non-hard recording deadline) and proposed next steps. No additional build or source change authorized.

### 0.9.5.14 — Registry Listener and Journal refactoring

ST-043 (2026-12-23). **Local validation and CI PASS. Installed acceptance pending.** Python 3.12 `scripts/validate.py` exercised registration order, duplicate delivery, detached publication, recovery of each missing event, interrupted claims, delayed Rename and same-alias Restore blocking stale writes. Manager dispatch ran with isolated handlers. Existing synchronization, segment, deletion recovery and restoration tests passed. [CI #195](https://github.com/Combinatix/entity-history-migrator/actions/runs/51447616244) passed all three jobs for `7439a769f5952c1d15b8dad97c400f00914b07ce`, including native HA compatibility, isolated reset and failed-setup Repair checks, and disposable InfluxDB content and Ledger persistence tests. The [build artifact](https://github.com/Combinatix/entity-history-migrator/actions/runs/51447616244/artifacts/17710652932) contains `entity_history_migrator-0.9.5.14.zip` from that commit.

For installed acceptance use a fresh isolated HA instance with Journal v5 and a disposable bucket. Check setup/reload, Lock Contention, all seven E2E groups (14 scenarios) and cleanup. Verify rapid changes, the optional Repair lifecycle and controlled restarts between saves. A v4 installation must block without silently changing metadata. No installed reset, database write or power-loss test was performed during this build.

### 0.9.5.15 — Advanced Reset Repair

ST-044 (2026-12-23). **Local validation and CI PASS. Installed acceptance pending.** Installed 0.9.5.14 stopped at the v4 Journal guard before reset (ST-043). A read-only local replay with a simulated Ledger found one failed custom archive in 119 entries. The new review selected exactly that rename and rejected execution without consent. The original Ledger was unavailable.

All 56 local checks passed. [CI #197](https://github.com/Combinatix/entity-history-migrator/actions/runs/51452515682) passed validation, native HA compatibility with disposable InfluxDB, and [packaging](https://github.com/Combinatix/entity-history-migrator/actions/runs/51452515682/artifacts/17713276257) for `8988ba1fa870e450a23b0cfe69883fdb16b48479`. Isolated tests exercised Standard Reset, Advanced Reset, missing consent, cancellation, active processing, invalid Timeline, changed export, backup failure, exact pending marker identity, backup manifest, scoped removal and reload. For installed acceptance verify the independent database backup, inspect the displayed target and affected stores, cancel first and check preservation. Only after explicit owner acceptance, verify backup, reload, compatible Ignore List and unchanged measurements. Lock Contention and 14 grouped scenarios remain pending.

### 0.9.5.16 — Advanced Reset submission fix

ST-045 (2026-12-23). **Local validation and CI PASS. Installed acceptance pending.** All 56 local checks passed. [CI #199](https://github.com/Combinatix/entity-history-migrator/actions/runs/51454828811) passed validation, native HA compatibility including the isolated Repair regression, disposable InfluxDB checks and [packaging](https://github.com/Combinatix/entity-history-migrator/actions/runs/51454828811/artifacts/17713559707) for `e351b4261794d816874b6fe1d0f0b550e2f17a77`. The frontend and live installation were not exercised.

Installed 0.9.5.15 reached the warning but failed on Submit. The advanced_confirm menu lacked its own handler. ST-044 mocked the menu builder and did not verify dispatch. The regression uses native HA form and menu builders, verifies step and option handlers, rejects missing or unchecked consent, checks the active-task guard, and requires one checked Submit to finish with one reset and one reload. A repeated submission cannot reuse the preview.

Installed acceptance requires an independently verified database backup. Review the target and scope, submit only with explicit consent, and verify metadata backup, reload, compatible Ignore List and unchanged history. Lock Contention and grouped E2E remain pending.

ST-045 follow-up (2026-12-24). Installed 0.9.5.16 completed Advanced Reset and reload. All 749 active identity and alias pairs matched the new baseline. Lock Contention passed and all seven E2E groups passed 14/14 in 375.805 s with 16 verified cleanups and 14 matched COPY/source DELETE checks. No independent full database comparison or backup restore. In a separate simulated database failure with deletion Repairs off, failed Delete metadata work was recorded but did not increment the Rename failure counter or block scanning. This behavior is unchanged in ST-046.

### 0.9.5.17 — Internal cleanup and indexed diagnostics

ST-046 (2026-12-24). **Local validation and CI PASS. Installed acceptance pending.** All 57 local checks passed. [CI #201](https://github.com/Combinatix/entity-history-migrator/actions/runs/51538479935) passed validation, native HA compatibility, isolated reset and disposable InfluxDB tests, and [packaging](https://github.com/Combinatix/entity-history-migrator/actions/runs/51538479935/artifacts/17747289926) for `b0576ed67e93c5ac4bad15e70765585fcdff7d96`. The 32 integration Python files decreased by 2,374 bytes and 56 lines. The compressed Actions artifact grew by 16 bytes. Checks cover persisted status strings, detached snapshots, cache invalidation after either store changes, registration, duplicate handling, restoration, deletion markers, Ignore List rollback and UI identities. Compare diagnostic selections and summary formats.

Local isolated comparison against 0.9.5.16 on the same historical data (119 Journal rows, 1,329 Timeline events). The four counters, current entries, grouped events and 199 restoration lookups agreed, including all 57 matches. Median of five samples for a full lookup sweep fell from 112.611 to 0.074 ms. Four count reads including one cold calculation fell from 51.027 to 0.084 ms per group (four groups per sample). These are method-level timings with in-memory historical rows, not a legacy loader, installed HA benchmark or prediction of E2E runtime.

Installed checks pending. Verify normal reload from 0.9.5.16 without reset, unchanged device IDs and counter updates through lifecycle changes. Use an isolated bucket for deliberate writes.

ST-046 follow-up (2026-12-24). Installed PASS for 0.9.5.17. The seven reported groups passed 14/14 with 16 verified fixture cleanups. TraceLog also contains a second complete Migrator pass, bringing the totals to 22/22 scenarios and 24 verified cleanups. Lock contention passed, 2/2 tasks, peak concurrency 1. This evidence predates Eventor.

### 0.9.5.18 — Eventor, phase 1

ST-047 (2026-12-24). **Local validation, exact-source CI and owner-reported installed diagnostics PASS.** All 59 local checks passed. In isolated storage, a failed Timeline save created no request. A failed Journal save left one durable fact, blocked further Journal writes and recovered exactly one request on reload. Verified duplicate suppression, estimated lifecycle registration, idempotent reconciliation, Timeline-only baselines, detached counts and invalidation on either publication. Existing claim, stale approval, cancellation, recovery and segment tests remain in the suite.

[CI #203](https://github.com/Combinatix/entity-history-migrator/actions/runs/51559324585) passed static validation, native HA compatibility, isolated reset/Repair regression, disposable InfluxDB regression and [packaging](https://github.com/Combinatix/entity-history-migrator/actions/runs/51559324585/artifacts/17756473085) at `d04601574f82cc486eaafa1ac1477d431cd8b40b`.

Owner-reported installed synthetic diagnostic results (2026-12-24): E2E All 14/14 PASS, every fixture cleanup verified, no failures or skips; lock contention PASS, two tasks and peak concurrency one. Keep the existing diagnostic coverage and timing. Independent database comparison, live write interruption, restart recovery during destructive writes and manual Repair UI acceptance remain open. No production trace or identifiers are published.

### 0.9.5.19 — Eventor A2

ST-048 (2026-12-24). Local validation PASS. Python 3.12 `scripts/validate.py` produced 61 PASS lines, including the production import boundary and isolated Eventor queries. Four lifecycle requests preserved their order and joined to the original facts. Completed migration evidence survived owner filtering and nested snapshot mutation. Offline `test_plans()` passed separately with HA imports isolated and disposable files. Native HA, CI, InfluxDB, installed E2E, lock contention and reload remain NOT TESTED for this build.
