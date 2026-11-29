# Orphanic — Recheck again and aggregated orphan management

**Status:** 0.8.5 feature-branch test build. A 0.8.1 scan displayed orphaned IDs in Home Assistant; 0.8.4 rendered grouped checkboxes, superseded by recursive navigation. HA runtime verification of 0.8.5 is pending.

## Definitions

An orphaned physical Entity ID is present in the configured InfluxDB history bucket as a `domain` and `entity_id` tag pair but absent from the current Home Assistant Entity Registry. Orphanic does not inspect the migration Timeline, Journal, Ledger, deletion decisions, or previous actions to classify orphans.

## Database backend isolation

Orphanic receives the existing configured `HistoryBackend` and invokes the database-neutral `list_physical_history()` method. It does not import InfluxDB clients or build Flux queries. The current InfluxDB Flux driver implements that method and returns full physical Entity IDs, record counts and actual first/last timestamps. Other database languages must implement the same backend contract, without changing Orphanic. Ignore List storage uses `backend.storage_identity`, not independent connection fingerprint logic.

## Manual full scan

- Trigger from the **Orphanic Scan** button in the Entity History Migrator device.
- Query all physical IDs with records, counts and actual first/last InfluxDB `_time` values.
- Compare the results to the current Entity Registry.
- Use one Repairs issue for all nonignored orphans. Persist the latest successful result and timestamp.
- Queries must be read-only. Never write, copy, or delete historical data.
- Do not run two overlapping scans. A failed scan must not overwrite a successful result or close an existing issue.

## Repairs issue (0.8.5)

- A single Orphan Detection issue represents all current nonignored orphans.
- **Primary:** compact menu grouped by domain, with orphan counts ordered descending; **Recheck again** queues a new scan.
- **Recursive navigation:** common-prefix groups of at least two IDs are native menu entries. At mixed levels include Individual entities (n); if no groups remain, show the leaf checkbox list directly. Collapse redundant common-prefix levels. Menu Back returns one visible level; no group can be selected as a checkbox.
- **Leaf:** initially unchecked individual Entity ID checkboxes. Action offers Ignore selected and ← Back. Back + Submit requires no selected IDs and returns one visible level. Future Delete actions require explicit confirmation.
- **Submit** opens a review of the exact selected Entity IDs. **Confirm** persists them in the standalone, editable Ignore List. **← Back** preserves unchanged selections; **← Domains** returns without saving.
- A successful scan with zero nonignored orphans closes the issue. Failed scans preserve prior results and issue state.

## Ignore List

The reusable entity_navigation module is available for a future settings navigation update. Configure remains unchanged in 0.8.5 pending validation of Repairs.

- Configure > Orphanic — Ignored entities lists persisted ignored IDs with native multi-select and Remove selected.
- Removing IDs starts a new scan so existing orphans reappear in the aggregated Repairs issue.
- Ignore List and findings are scoped to InfluxDB URL, organization and bucket.
- Ignore entries are independent of migration Journal, Timeline, Ledger, and previous migrator repair decisions.

## Future bulk operations (not included in 0.8.0)

- Later versions may add **Delete selected** and **Delete all** to the same aggregated Repairs model.
- A destructive operation requires a separate confirmation showing the exact selected Entity IDs and record counts.
- The worker must recheck current InfluxDB and Entity Registry status immediately before each deletion, independently log each outcome, then run a full scan.
- The issue should close only after a successful scan confirms zero nonignored orphans.
- Do not rely on an opened flow remaining in sync while a bulk job runs.
