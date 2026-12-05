# Entity History Migrator — Test Register

**Last updated:** 2026-12-04 (0.8.23 handover baseline)  
**Last stable packaged build:** `0.7.13` (prior testing baseline)  
**Feature-branch test build:** `0.8.23` (CI, idle reload and synthetic runtime synchronization PASS; remaining DB scenarios open)  
**User-reported Orphanic test versions:** `0.8.0` (first scan failed), `0.8.1` (111 orphans displayed)  
**Last runtime-validated migration baseline:** `0.7.7`  
**Integration:** `entity_history_migrator`  
**Backend:** InfluxDB Flux  
**Runtime target in the recorded tests:** private production bucket (name redacted)  
**InfluxDB environment:** InfluxDB OSS 2.9.1; organization name omitted

This document is the persistent register of manual, runtime and static tests. It is not an automated test suite. The integration package currently contains no pytest or Home Assistant test suite.

The register deliberately distinguishes a test that was observed in a runtime log from a result confirmed by the user or checked only by static analysis. Do not promote a test to PASS merely because the corresponding feature exists in the source code.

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
| **DEFERRED — ORPHANIK** | Detection is intentionally assigned to the future independent Orphanik process, not the migration Worker. |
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

These are intentionally not marked as failures. They are gaps in the current test evidence or future capabilities. A row marked `COVERED` has since been exercised and points to its completed runtime-test entry above.

| ID | Scenario | Status | Notes |
|---|---|---|---|
| FUT-001 | Orphanik: enumerate every physical `domain/entity_id` in InfluxDB and compare it with the current Entity Registry | **NOT TESTED** | Orphanik is only a proposal; no implementation exists yet. |
| FUT-002 | Orphanik: retrieve actual first and last sample timestamps for each physical entity | **NOT TESTED** | Must use actual Influx `_time` values, not ownership boundaries or ledger `created_at`. |
| FUT-003 | Storage identity mismatch between an existing journal and a newly selected InfluxDB target | **NOT TESTED** | Rename journal entries are not yet bound to the selected storage identity. This is an audit finding and requires a future fix/test. |
| FUT-004 | Multiple different renames while the integration is unloaded | **ACCEPTED LIMITATION** | Tested A → B → A while unloaded. The final Registry state cannot reveal the intermediate alias. The user explicitly chose to retain this limitation and not complicate the main Worker. |
| FUT-005 | Merge blocked for incompatible physical units | **COVERED — EH-021** | Confirmed in 0.7.7: Current (`A`) versus Voltage (`V`) blocked Merge; rename-back preserved the conflicting history unchanged. |
| FUT-006 | Restart recovery during Delete, conflict Delete and Archive writes | **NOT TESTED** | Historical restart recovery evidence covers Ready and Merge only. |
| FUT-007 | Entity Registry deletion/restore racing with a write already in progress | **NOT TESTED** | Audit identified a possible journal-state consistency race; no runtime reproduction is recorded. |
| FUT-008 | Revalidate a custom archive entity ID if Home Assistant claims it after approval but before writing | **NOT TESTED** | Audit identified that the worker rechecks Influx emptiness but not Registry ownership immediately before the first archive write. |
| FUT-009 | User-facing recovery flow for a persisted failed write | **NOT TESTED** | Failed writes are not automatically retried; no dedicated recovery Repair exists yet. |
| FUT-010 | Trace-file failure (disk full / open error) must not interrupt a database operation | **NOT TESTED** | Audit identified that trace I/O errors are not fully isolated. |
| FUT-011 | Malformed individual timeline or journal rows | **NOT TESTED** | Top-level storage validation exists, but per-row schema validation is incomplete. |
| FUT-012 | Enforce all declared backend capabilities before using a backend operation | **NOT TESTED** | The engine checks only some declared capabilities. |
| FUT-013 | Display temporal overlap between history ranges | **NOT TESTED** | Not included in the 0.7.8 UI scope. First seen / Last seen display is implemented in 0.7.8; overlap visualization remains a separate possible enhancement. |
| FUT-014 | Detect orphaned history left by entity deletion during downtime | **DEFERRED — ORPHANIK** | The main Worker will not be changed to reconstruct missed lifecycle events. The future independent Orphanik process will compare InfluxDB entity IDs against the current Entity Registry and report orphaned history. |
| FUT-015 | Orphanic: Recheck again (original per-issue proposal) | **IMPLEMENTED — aggregated issue; full runtime edge-case coverage pending** | Original 0.7.12 proposal superseded by a single aggregated Repair. Recheck requests a fresh inventory vs Registry and live State Machine subject to the Migrator gate; unsuccessful scans retain confirmed findings unless independently invalidated. See [`docs/ORPHANIC_RECHECK.md`](docs/ORPHANIC_RECHECK.md). |
| FUT-016 | Rename historical data: fixed Entity ID domain in Archive Entity ID field | **PLANNED — NEXT VERSION** | Match the standard Home Assistant entity-ID editor style: display the domain (e.g. `sensor.`) as a non-editable prefix and allow editing only the object ID. Pre-fill the current suggested archive name; combine the fixed domain and entered object ID before running all existing full-ID, domain, Registry, Timeline and InfluxDB availability checks. Use a native Home Assistant selector if it supports this in a Repairs form, without a custom frontend. Copy / Restore icons are optional polish, not a functional requirement. |
| FUT-017 | Migrator Action dropdown navigation | **PLANNED** | Reuse the Orphanic native Action dropdown with ← Back followed by Submit in suitable Migrator forms. Preserve in-progress selection and form values when navigating back; avoid custom frontend changes. Do not alter existing Migrator flows until separately agreed. |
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

## How to add future test results

1. Assign the next unused stable ID (`EH-027`, `ST-013`, `FUT-016`, etc.). Do not recycle old IDs.
2. Record the exact integration version and test date.
3. Describe the initial state and action, not just the feature name.
4. Record expected and actual results, including record and measurement counts where relevant.
5. Link or name the supporting log, JSON export, screenshot or user confirmation.
6. Keep previous failures in the register and add a separate row for the version that fixes them.
7. Use **NOT TESTED** when there is no evidence. Do not infer a PASS from static code inspection.

### New test entry template

```markdown
| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| EH-XXX | Short, reproducible scenario | 0.x.x | NOT TESTED | Expected result; actual result; evidence filename and timestamp. |
```

---

**Current conclusion:** Version 0.7.7 remains the last runtime-validated migration baseline. Version 0.7.11's Repairs terminology and Rename historical data cleanup were visually reviewed by the user (partial coverage in EH-027). Version 0.7.12 shortens Repairs dialogs and corrects custom archive Back navigation. Version 0.7.13 unifies user-facing Repairs timestamps in the Home Assistant local timezone; runtime review is pending (EH-031). The migration Worker, Timeline, Journal, Ledger, backend write workflows and startup reconciliation remain unchanged. Orphanik and storage-identity protection are not implemented.

### 0.8.11 runtime checks (NOT TESTED)

- EH-047: Upgrade existing installation: Migrator and Orphanic devices contain seven and five entities respectively; unique IDs and existing Entity IDs remain unchanged, including disabled entities. Check fresh installation and Recreate entity IDs separately.
- EH-048: Configure renders three sections, connection summary and existing values; Submit saves only existing settings keys, retains other options; Manage Ignore List routes without saving other edits, Back restores current saved settings.
- EH-049: Clear from a leaf with empty or partial selection clears all cached records, issue disappears, count reaches zero at next poll, Ignore List and last scan survive restart, a new scan recreates findings; verify failed save and active scan rejection; no InfluxDB writes.

### 0.8.12

- Configure opens Settings or Orphanic — Manage Ignore List. Settings displays backend-supplied read-only connection details; connection editing is not supported.
- Migrator diagnostics: Queued (pending/analyzing/retry/ready/migrating/approved), Completed (retained completed revisions), Skipped (retained ignored/no-source revisions), Failed (current failed revisions). Queued and Failed count current revisions, not time windows. Retired Ready, Conflicts, Approved, Ignored and No source entities are removed from the registry; ordinary deletion handling applies.
- Clear selected until next scan is the first/default Orphanic action; removes only checked active cached IDs, not history or ignored entries.
- Orphanic Blocked by Migrator exposes reason attribute. Manual scans are refused during unfinished, conflict or failed current migrations, open Migrator issues, or queued/review/failed deletion decisions. Gate checked before and after querying. No auto-retry or history deletion added. Failed migrations may require recovery before a scan can run.

HA runtime checks pending: native menu and ConstantSelector rendering, registry cleanup and ordinary deletion Repairs, counters and blocked sensor, partial clear persistence, blocked scan and recheck.

### 0.8.13 runtime checks (NOT TESTED)

- Scan status reports blocked when a scan is refused or discarded because of Migrator. The result remains until the next accepted scan request; restart restores the existing persisted last-scan information, not transient blocked/error status.
- Rename Orphanic actions to Add to Ignore List and Delete history of selected entities from DB; shorten both selection dialog descriptions while retaining the field-record count explanation and conditional destructive warning. Delete remains informational only.
- Add English description attributes to all ten entities; exclude description from HA Recorder while retaining the dynamic reason attribute on Blocked by Migrator.
- No changes to migration logic, scan gate criteria, database operations, Settings navigation, or persistent formats.

Verify the blocked status after pressing Scan, retention after gate clears, successful retry, all ten descriptions in entity Details, reason retention, shortened dialogs and conditional warning. User confirmed 0.8.12 five deletion Repairs and working Orphanic scan blocking/unblocking; this does not establish full migration regression coverage.

### 0.8.14 runtime checks (NOT TESTED)

- Add Orphanic Clear Scan diagnostic button with an English description excluded from Recorder. It clears all cached records, Last scan, blocked/error status and the aggregated Repair; preserves the Ignore List and does not change database history.
- Migrator invalidates the cache for Entity Registry create, remove and actual Entity ID rename events; ordinary metadata changes do not clear it. Also invalidate after detected startup reconciliation or existing Migrator blocking work. A transient gate prevents scans while a lifecycle event is being recorded.
- Generation token and a shared state lock serialize cache changes and persistence. An in-flight query is allowed to finish; invalidated results and errors are discarded, then Scan status is not_scanned. Repeated scan requests cannot overlap. No automatic new scan is started by Clear Scan.
- If clearing persistent storage fails, stale in-memory findings stay invalidated and the failure is logged/reported; a subsequent clear retries persistence. A restart before a successful save may recover the old persisted snapshot.
- No changes to migration algorithms, persistent schemas, existing unique IDs, backend queries, or directory structure.

Test manual Clear Scan with active and ignored findings; restart and confirm persisted empty cache and retained Ignore List. Trigger rename, create, remove and metadata-only update. Trigger Clear Scan during database query and scan persistence; verify no stale Repair returns. Verify a fresh manual scan works after Migrator unblocks.

### 0.8.15 runtime checks (NOT TESTED)

- Keep Orphanic scan records and last successful scan only in RAM. Every HA restart or integration reload starts with an empty inventory, not_scanned status and no Orphanic Repair; only Ignore List and database identity are persisted.
- Ignore legacy stored scan results and remove the legacy cache fields from the matching store on load. The existing Ignore List and storage key/version are preserved; a failed legacy cleanup is logged but does not restore stale results.
- Clear Scan and partial Clear selected no longer write the scan cache to storage. Preserve generation invalidation, shared lock, manual scan policy and existing Migrator scan gate.
- Orphaned entities returns unknown until a valid scan exists, then the actual cached count including zero. Last scan remains unknown when no successful scan exists in this session.
- Use wildcard Scope labels (sensor.*, sensor.esp_*, *) in both Orphanic Repairs and Ignore List; selection logic is unchanged.
- No changes to migration algorithms, history operations, existing unique IDs or source directory layout.

Check old Ignore List survives upgrade and restart; old Repair disappears; scan status not_scanned, Last scan and Orphaned entities unknown. Confirm zero after a successful empty scan, Clear Scan and rename reset, partial clear keeps valid timestamp, both wildcard Scope dialogs, and no scan-cache disk writes. Automated isolated tests cover storage migration, Ignore List writes and rollback, count projection, wildcard labels and generation races.

### 0.8.16 automated and runtime checks

- Move Migrator-specific Timeline, Journal, Ledger, ownership, status and Repairs into migrator/; split Orphanic into orphanic/manager.py and orphanic/repairs.py. Keep HA platform entry points and shared Worker in the integration root, with a thin Repairs dispatcher.
- Extract TraceLog into trace.py and preserve original logger names and trace file behavior.
- Use HA split_entity_id, ConfigEntries.async_entries(include_disabled=False) and UNIT_CONVERTERS; share unit_classes and display timestamp formatting in helpers.py. Invalid timestamp display is consistently Unavailable; missing remains an em dash. Native split rejects IDs with an empty domain or object ID.
- Share the per-flow history bounds cache helper without sharing data between flows, and reuse Journal.current_conflicts.
- Retain all entity/device IDs, storage keys/versions, ledger measurement, issue IDs, existing navigation, five-second polling and manual scan policy. No migration algorithm, backend query, or history operation changes.
- Preserve existing isolated tests and add a separate native HA 2026.11.0 compatibility job for units, timestamps, entity IDs, config entry filtering, imports and identifiers. Runtime validation against the user's HA and InfluxDB remains necessary.

Manual upgrade: remove the previous integration directory before copying the new one; do not remove .storage files. Verify startup, persisted Journal/Timeline and Ignore List, all existing entity and device IDs, conflict/deletion Repairs, trace logging, Orphanic Scan/Clear Scan and Settings. Use a disposable history target for migration write tests.

### 0.8.17 runtime tests (partially user-verified)

- Entity Restoration automatically resolves a previously unapproved Deletion Repair when the same stable registry identity is restored. The exact Delete–Restore pair remains in Timeline; no new persistent schema, deletion decision or history write is introduced by restoration.
- Apply the same rule to startup reconciliation, live restores and late deletion Repair publication. A stale confirmation cannot admit a new approval after restoration; already admitted queued/review/failed decisions and interrupted Ledger decisions remain actionable. Completed decisions remain final. If the Ledger cannot be read, retain the Repair conservatively.
- Trace successful restoration reconciliation. Preserve existing physical ownership boundaries and post-deletion history protection.
- Share domain/prefix navigation, snapshots, Select All, Back, leaf preselection and submission validation in EntitySelectionFlow; keep concrete actions and HA form schemas in their original flows.
- Standardize initial Repair headers: Migrator — Resolve history conflict; Migrator — Resolve deleted entity history; Orphanic — Resolve orphaned entity history. HA supplies the native subtitle.
- Existing Worker, migration algorithms, history queries, persistent storage keys, devices, entity IDs, scan policy and five-second polling remain unchanged.

Upgrade with the user's existing unresolved restored-entity Repair still open. Verify it disappears, Orphanic unblocks if no other work exists, and all history remains. Restart again; no recurrence. Test Delete → Restore before/after issue publication, rapid Delete → Restore → Rename, repeated delete/restore of same registry ID, distinct registry IDs sharing an alias, stale confirmation, and approved queued/active decisions on disposable data only. Test both shared navigation flows, stale selections, Select All, Back, warnings, Ignore List and unchanged Scope labels.

User report, 2026-12-04: Existing restored-entity Repair disappeared after Core restart; live restoration also removed Deletion Repair. Orphanic scan results were invalidated on lifecycle changes. User subsequently reported all OK in the navigation/settings test discussion. Individual unreported edge cases and approved destructive-operation tests are not independently verified.

### 0.8.18 runtime checks (PARTIAL — user confirmed display)

- Open Settings → General: inherited notice first, compact multiline connection values in correct order, logging checkbox last. Check readability, no clipping and no editing in HA frontend.
- Submit with changed/unchanged settings; preserve unrelated options, migration delay and deletion Repair setting; no connection details persisted.
- Confirm absent linked connection is displayed honestly if applicable.
- Existing 0.8.17 regression tests remain applicable.

**Checkpoint verification, 2026-12-04:** [CI run 47330081970](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970) — static validation and native-ha-compatibility both completed successfully. User installed 0.8.18 and confirmed the General settings work and appear as a locked text field. Specific option-persistence, unavailable-connection and destructive-operation runtime edge cases are not independently confirmed. See the [development checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md).

### Ownership revision — Issue #2 (2026-12-04)

**USER-REPORTED FAILURE (0.8.18):** Delete counter.aaaa3 → Keep history → create counter.aaa → rename to counter.aaaa3; no conflict Repair appeared. Expected distinct registry identities; exact IDs, counts, time boundaries and trace evidence remain to be verified. Source inspection confirms the current analysis can miss target history outside the analyzed ownership windows and that normal Create does not queue analysis. The 0.9.x revision is planned, not implemented or tested. See the [current checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) for the full planned acceptance matrix and [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2). Actual Orphanic Deletion is provisionally deferred to 0.10.x; it remains a prerequisite for 1.0.0.

### 0.8.19 — History synchronization and trace (test candidate)

- Automated isolated tests: shared history lock across callers, no overlap, release on exception, cancellation while waiting, repeated cancellation during real executor work, trace operation correlation, current revision checks and Worker dispatch coverage. CI outcome must be checked against the exact build commit.
- Runtime **NOT TESTED**: rapid rename of a queued entity during a large queue; Delete/Restore and Repair preparation during active migration; reload during COPY/DELETE/metadata write; DB outage; startup reconciliation; Ready, Merge, conflict Delete, Archive, Ignore, deletion Keep/Delete and Orphanic regression. Use a disposable bucket and check exact source/target counts, owned intervals and persistent state.
- Trace acceptance: match operation IDs for LOCK ACQUIRED/RELEASED and Ledger APPEND/SKIP/ERROR; protected intervals must not overlap. Check cancellation while waiting and during executor writes, file rotation and diagnostic failures. The lock does not provide external-writer atomicity or new crash-recovery semantics.
- Issue #2 and the existing ownership behavior are unchanged; ownership revision remains deferred to 0.9.x.

**0.8.19 verification, 2026-12-04:** [CI run 47398687742](https://github.com/Combinatix/entity-history-migrator/actions/runs/47398687742): validate and native-ha-compatibility succeeded. Runtime trace confirms restart reconciliation, ordinary rename (15 verified intervals) and rapid consecutive rename to a new name (17 verified intervals, including intermediate history), followed by successful Orphanic scan. User also reports rename-back and deletion/migration tests; actual concurrent lock waiting has not yet been observed. No general production-history or crash-recovery guarantee.

### 0.8.20 — Runtime diagnostic Action (test candidate)

- Isolated checks: real shared helper, three synthetic tasks, exclusion and wait measurement, cancellation drains all participants, intentionally unprotected helper produces FAIL. Native HA compatibility: admin-service registration API, schema bounds and service cleanup. CI outcome pending.
- Runtime acceptance: enable Trace logging, reload, run `entity_history_migrator.run_test` in Developer Tools → Actions with `test: lock_contention`. Expect PASS, matching lock acquisition/release, WAIT for contenders and no overlap; repeat with five tasks. Confirm no history or persistent metadata mutation caused by test, normal migration resumes, duplicate calls and invalid parameters rejected, disabled trace removes Action, unload during test drains participants. Do not run alongside intentional production work.
- This exercises the actual shared lock in HA Core, not concurrent real Registry Listener, Worker or Repairs database writes. Those runtime races and recovery cases remain separate tests.

**0.8.20 verification, 2026-12-04:** [CI run 47418082144](https://github.com/Combinatix/entity-history-migrator/actions/runs/47418082144): both jobs succeeded. HA runtime contention test PASS: 5/5 completed, peak active 1, holder 10s, four waits 10.001–10.003s, total 10.005s. Trace confirms four WAIT, five matching ACQUIRED/RELEASED, no overlap, all outcomes ok. This verifies the actual shared synchronization helper, not contention between real database operations.

### 0.8.21 — Runtime synchronization regression suite (test candidate)

- `run_test` with `test: all` runs contention, waiter cancellation, holder cancellation, exception, stress (200 operations), and repeated executor cancellation; each test can also run individually. PASS requires successful assertions, fresh probe entry where applicable, no overlapping critical sections, and executor drain before follower entry. No database or persistent metadata writes.
- CI: existing isolated regressions plus explicit quiet-mode check, native suite execution using a real executor, failure continuation and busy-lock SKIP. CI outcome pending.
- Runtime acceptance: enable Trace logging, run `test: all` while Migrator is idle, verify 6/6 PASS, no leaked lock, and later ordinary migration. Verify normal acquisition/release no longer spam the log, WAIT/CANCELLED and abnormal releases remain, and diagnostics retain detailed traces except stress summary. Reload during tests and real write races remain separate runtime tests.
- Future regression coverage: actual migrations (rename, rapid revisions, bulk, restore, conflict actions, recovery), Orphanic gate and scan, consistency/ownership checks and disposable-bucket integration scenarios. Doctor deferred; no new tests for ownership policy or real DB mutations in this build.

**0.8.21 verification:** CI [47423284892](https://github.com/Combinatix/entity-history-migrator/actions/runs/47423284892): both jobs PASS. User-provided runtime response: all 6 PASS, 0 FAIL/ERROR/SKIP, 10.011 s, stress 20 tasks / 200 operations / peak active 1, repeated executor cancellation drained before follower. Not a real database concurrency test.

### 0.8.22 — Pre-ownership cleanup (test candidate)

- Isolated tests: positive completion marker selection requires recorded deletion and complete decision; missing/pending evidence is not sufficient. Archive guard rejects Registry and State Machine claims. Native diagnostic suite checks fail-stop and busy-lock skip.
- Runtime acceptance pending: restart with completed Keep/Delete, unresolved and restored deletion events; check issues, recovery and no unnecessary history queries. Repeat `test: all`, ordinary rename and Orphanic scan. Measure startup duration before/after; CPU not measured. Check archived-ID race in disposable bucket. Journal indexing preserves persisted format; verify legacy and crash recovery. No complete DB write/recovery suite or proof of tag preservation.

**0.8.22 verification:** CI [47426467011](https://github.com/Combinatix/entity-history-migrator/actions/runs/47426467011): both jobs PASS. User-provided runtime suite: 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.018 s, 20 tasks / 200 operations, peak active 1. Two startup traces show three Restoration messages, no logged production lock acquisitions or Ledger writes; visible restoration-to-worker spans 1.379 s and 1.303 s. Earlier 0.8.20 span 4.607 s has a different start event, so not a comparable setup benchmark. STOP-to-START 30.692 s vs 30.592 s includes Core restart. No CPU measurement or direct confirmation of all Repairs/recovery cases.

### 0.8.23 — Lifecycle timing (test candidate)

- Isolated unload success/false-return trace tests and static setup ordering checks. CI pending.
- Runtime: with Trace logging enabled, run native HA Reload config entry Action for EHM while idle. Expect separator at setup, SETUP START/DONE and UNLOAD START/DONE with nonnegative monotonic durations, separate WORKER START/STOP; HA may stop background tasks outside the unload callback. No new diagnostic service. Run existing suite and verify normal startup. Callback timing does not measure total Core restart or CPU.

**0.8.23 verification, 2026-12-04:** [CI run 47429614478](https://github.com/Combinatix/entity-history-migrator/actions/runs/47429614478), both validate and native-ha-compatibility PASS. Runtime log: suite 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.017 s. Core restart setup 3.054 s; two idle native Reload config entry Actions: setup 2.319 s and 2.391 s (mean 2.355 s), unload callbacks 0.002 s each. Full measured unload-start to setup-done spans 2.324 s and 2.395 s. Both reloads show UNLOAD START → UNLOAD DONE → WORKER STOP → SETUP START → WORKER START → SETUP DONE, with the three Restoration messages before Worker startup. No error outside deliberate diagnostic exception/cancellation observed in these cycles. Worker stop is outside unload callback; no assertion of that ordering during all failure/busy cases. Trace demonstrates lifecycle timing, not CPU use, exact DB-query counts or full Repairs acceptance. Previous 0.8.20 only logged a 4.607 s visible restoration-to-worker span, not a comparable setup benchmark. Preserve the outstanding recovery, real database concurrency, archive race, full Orphanic and ownership tests. See [handover checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md).
