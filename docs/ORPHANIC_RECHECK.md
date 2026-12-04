# Orphanic — Recheck again and aggregated orphan management

**Status:** 0.8.18 feature-branch test build. User confirmed 0.8.9 Select All and Ignore List actions; complete runtime validation remains pending. Scan gating is introduced in 0.8.12. Shared TraceLog uses the General settings option and `[Orphanic]` prefix.

## Definitions

An orphaned physical Entity ID is present in the configured InfluxDB history bucket as a `domain` and `entity_id` tag pair but absent from both the current Home Assistant Entity Registry and live State Machine. Orphanic does not inspect the migration Timeline, Journal, Ledger, deletion decisions, or previous actions to classify orphans.

## Database backend isolation

Orphanic receives the existing configured `HistoryBackend` and invokes the database-neutral `list_physical_history()` method. It does not import InfluxDB clients or build Flux queries. The current InfluxDB Flux driver implements that method and returns full physical Entity IDs, record counts and actual first/last timestamps. Other database languages must implement the same backend contract, without changing Orphanic. Ignore List storage uses `backend.storage_identity`, not independent connection fingerprint logic.

## Manual full scan

- Trigger from the **Orphanic Scan** button in the Entity History Migrator device.
- Query all physical IDs with records, counts and actual first/last InfluxDB `_time` values.
- Compare the results to the union of the current Entity Registry and State Machine, read dynamically after the database query. Absence from both is not proof of permanent deletion during reload/startup.
- Use one Repairs issue for all nonignored orphans. Persist the latest successful result and timestamp.
- Queries must be read-only. Never write, copy, or delete historical data.
- Do not run two overlapping scans. A failed scan must not overwrite a successful result or close an existing issue.

## Repairs issue (0.8.9)

- A single Orphan Detection issue represents all current nonignored orphans.
- **Primary:** compact menu grouped by domain, with orphan counts ordered descending; **Recheck again** queues a new scan.
- **Recursive navigation:** common-prefix groups of at least two IDs are native menu entries. At mixed levels include Individual entities (n); if no groups remain, show the leaf checkbox list directly. Collapse redundant common-prefix levels. Menu Back returns one visible level; no group can be selected as a checkbox.
- **Select All (n):** available at the root and every grouped menu; opens a flat list of all IDs in scope, prechecked, and returns to the originating menu via Back. At root it spans all domains. The same applies in Ignored entities.
- **Record counts:** labels append cached field-record counts from the last successful scan; unknown means no cached count. Counts are not live, and labels never change physical IDs.
- **Leaf:** initially checked individual Entity IDs. Action offers Clear selected until next scan, Add to Ignore List, Delete history of selected entities from DB and ← Back. Back + Submit requires no selected IDs and returns one visible level. Delete selected shows an informational notice only; no historical operation.
- **Add to Ignore List → Submit** persists exactly the checked Entity IDs immediately, without a review step. Delete selected displays a conditional ConstantSelector warning on HA 2026.11+ or a warning in the dropdown on older versions. Submit only shows Not implemented yet with native Close. All terminal notices use native Close; Back during navigation is unchanged.
- A successful scan with zero nonignored orphans closes the issue. Failed scans preserve prior results and issue state.

## Ignore List

Configure now uses the same reusable entity_navigation module as Repairs.

- Configure > Orphanic — Manage Ignore List browses persisted ignored IDs using native domain/prefix menus, checked leaf lists, Back, and Remove from Ignore List → Submit (no confirmation step).
- Removing IDs starts a new scan so existing orphans reappear in the aggregated Repairs issue.
- Ignore List and findings are scoped to InfluxDB URL, organization and bucket.
- Ignore entries are independent of migration Journal, Timeline, Ledger, and previous migrator repair decisions.

## Future bulk operations (not included in 0.8.0)

- Later versions may enable **Delete selected** in the aggregated Repairs model; Select All supplies the explicit selection, not a separate Delete all operation.
- Planned Delete selected uses the explicit checked Entity IDs and a destructive-operation warning in the original form before Submit, without a separate confirmation step. Actual deletion is not implemented; backend validation and safety requirements must be reviewed before enabling it.
- Future Orphanic deletion job on the common Worker (planned for 0.9.0, not implemented): recheck current InfluxDB, Entity Registry and State Machine immediately before each entity deletion; skip entities that exist again. Delete and verify individually, continue on entity-specific failure, stop on systemic failure; do not automatically retry. Log each outcome and summary, then run a full scan even after partial failure. Prevent concurrent Orphanic deletion jobs and coordinate with Migrator writes to affected history. This is a future design, not implemented in 0.8.9.
- The issue should close only after a successful scan confirms zero nonignored orphans.
- Do not rely on an opened flow remaining in sync while a bulk job runs.

## Scope after 0.8.11

Global blocking while Migrator has unresolved work has been proposed in place of per-ID protection, but exact blocking and failed-state handling are deferred. Scan stays independent of Worker; no automatic startup or periodic scan. Source file reorganization remains deferred. No changes to Migrator functionality without explicit approval.

**Clear selected until next scan:** from the Action dropdown, Submit removes only selected active Entity IDs from the cached inventory. The persisted Ignore List and last scan timestamp are retained; other cached counts remain available. No database history is touched. A later successful scan may recreate the issue. Clearing is rejected while a scan is running.

### 0.8.12

- Configure opens Settings or Orphanic — Manage Ignore List. Settings displays backend-supplied read-only connection details; connection editing is not supported.
- Migrator diagnostics: Queued (pending/analyzing/retry/ready/migrating/approved), Completed (retained completed revisions), Skipped (retained ignored/no-source revisions), Failed (current failed revisions). Queued and Failed count current revisions, not time windows. Retired Ready, Conflicts, Approved, Ignored and No source entities are removed from the registry; ordinary deletion handling applies.
- Clear selected until next scan is the first/default Orphanic action; removes only checked active cached IDs, not history or ignored entries.
- Orphanic Blocked by Migrator exposes reason attribute. Manual scans are refused during unfinished, conflict or failed current migrations, open Migrator issues, or queued/review/failed deletion decisions. Gate checked before and after querying. No auto-retry or history deletion added. Failed migrations may require recovery before a scan can run.

### 0.8.13

- Scan status reports blocked when a scan is refused or discarded because of Migrator. The result remains until the next accepted scan request; restart restores the existing persisted last-scan information, not transient blocked/error status.
- Rename Orphanic actions to Add to Ignore List and Delete history of selected entities from DB; shorten both selection dialog descriptions while retaining the field-record count explanation and conditional destructive warning. Delete remains informational only.
- Add English description attributes to all ten entities; exclude description from HA Recorder while retaining the dynamic reason attribute on Blocked by Migrator.
- No changes to migration logic, scan gate criteria, database operations, Settings navigation, or persistent formats.

### 0.8.14

- Add Orphanic Clear Scan diagnostic button with an English description excluded from Recorder. It clears all cached records, Last scan, blocked/error status and the aggregated Repair; preserves the Ignore List and does not change database history.
- Migrator invalidates the cache for Entity Registry create, remove and actual Entity ID rename events; ordinary metadata changes do not clear it. Also invalidate after detected startup reconciliation or existing Migrator blocking work. A transient gate prevents scans while a lifecycle event is being recorded.
- Generation token and a shared state lock serialize cache changes and persistence. An in-flight query is allowed to finish; invalidated results and errors are discarded, then Scan status is not_scanned. Repeated scan requests cannot overlap. No automatic new scan is started by Clear Scan.
- If clearing persistent storage fails, stale in-memory findings stay invalidated and the failure is logged/reported; a subsequent clear retries persistence. A restart before a successful save may recover the old persisted snapshot.
- No changes to migration algorithms, persistent schemas, existing unique IDs, backend queries, or directory structure.

### 0.8.15

- Keep Orphanic scan records and last successful scan only in RAM. Every HA restart or integration reload starts with an empty inventory, not_scanned status and no Orphanic Repair; only Ignore List and database identity are persisted.
- Ignore legacy stored scan results and remove the legacy cache fields from the matching store on load. The existing Ignore List and storage key/version are preserved; a failed legacy cleanup is logged but does not restore stale results.
- Clear Scan and partial Clear selected no longer write the scan cache to storage. Preserve generation invalidation, shared lock, manual scan policy and existing Migrator scan gate.
- Orphaned entities returns unknown until a valid scan exists, then the actual cached count including zero. Last scan remains unknown when no successful scan exists in this session.
- Use wildcard Scope labels (sensor.*, sensor.esp_*, *) in both Orphanic Repairs and Ignore List; selection logic is unchanged.
- No changes to migration algorithms, history operations, existing unique IDs or source directory layout.

### 0.8.16

- Move Migrator-specific Timeline, Journal, Ledger, ownership, status and Repairs into migrator/; split Orphanic into orphanic/manager.py and orphanic/repairs.py. Keep HA platform entry points and shared Worker in the integration root, with a thin Repairs dispatcher.
- Extract TraceLog into trace.py and preserve original logger names and trace file behavior.
- Use HA split_entity_id, ConfigEntries.async_entries(include_disabled=False) and UNIT_CONVERTERS; share unit_classes and display timestamp formatting in helpers.py. Invalid timestamp display is consistently Unavailable; missing remains an em dash. Native split rejects IDs with an empty domain or object ID.
- Share the per-flow history bounds cache helper without sharing data between flows, and reuse Journal.current_conflicts.
- Retain all entity/device IDs, storage keys/versions, ledger measurement, issue IDs, existing navigation, five-second polling and manual scan policy. No migration algorithm, backend query, or history operation changes.
- Preserve existing isolated tests and add a separate native HA 2026.11.0 compatibility job for units, timestamps, entity IDs, config entry filtering, imports and identifiers. Runtime validation against the user's HA and InfluxDB remains necessary.

### 0.8.17

- Entity Restoration automatically resolves a previously unapproved Deletion Repair when the same stable registry identity is restored. The exact Delete–Restore pair remains in Timeline; no new persistent schema, deletion decision or history write is introduced by restoration.
- Apply the same rule to startup reconciliation, live restores and late deletion Repair publication. A stale confirmation cannot admit a new approval after restoration; already admitted queued/review/failed decisions and interrupted Ledger decisions remain actionable. Completed decisions remain final. If the Ledger cannot be read, retain the Repair conservatively.
- Trace successful restoration reconciliation. Preserve existing physical ownership boundaries and post-deletion history protection.
- Share domain/prefix navigation, snapshots, Select All, Back, leaf preselection and submission validation in EntitySelectionFlow; keep concrete actions and HA form schemas in their original flows.
- Standardize initial Repair headers: Migrator — Resolve history conflict; Migrator — Resolve deleted entity history; Orphanic — Resolve orphaned entity history. HA supplies the native subtitle.
- Existing Worker, migration algorithms, history queries, persistent storage keys, devices, entity IDs, scan policy and five-second polling remain unchanged.

### 0.8.18

- Settings → General shows the inherited connection notice first and the database type, URL, organization, bucket and SSL verification in one native read-only multiline field, followed by the trace checkbox. The frontend renders ConstantSelector labels as plain text with a fixed 24 px margin between fields, so a native multiline text selector is used instead of custom frontend styling.
- Connection values are informational only, contain no credentials, and are not saved as options. An unavailable linked connection is reported explicitly.
- No changes to worker, migrations, restoration, Orphanic navigation, scan behavior, deletion, storage or backend connection handling.
