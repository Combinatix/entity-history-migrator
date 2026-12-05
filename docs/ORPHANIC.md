# Orphanic — scanner and orphaned history management

**Implemented:** 0.8.23. Read-only history access. See [TESTS](../TESTS.md) for verification and [ROADMAP](../ROADMAP.md) for milestones. This specification supersedes the original per-issue Recheck proposal.

## Definition and boundaries

An orphan is a stored physical Entity ID absent from both Entity Registry (including disabled entities) and State Machine. The Ignore List filters active findings; it does not change classification. Absence is a snapshot observation, not proof of deletion or ownership.

The independent Scanner calls `HistoryBackend.list_physical_history()`, not Worker, Timeline, Journal or Ledger. The Flux backend inventories nonempty `domain`/`entity_id` pairs from the Unix epoch, returning field-record counts and first/last sample timestamps. Incomplete results fail the scan. No history or Ledger writes.

## Manual scan and Recheck again

- **Scan** on the Orphanic device or **Recheck again** in Repairs requests a full background inventory. No startup or periodic scan; no overlapping scans.
- Check **Blocked by Migrator** before querying and before publishing: unfinished, conflicting or failed current migrations; open Migrator Repairs; queued/review/failed deletion requests for this storage identity; lifecycle processing in progress.
- Compare inventory against live Registry and State Machine after the query. Publish only results from the current scan generation when the gate permits.
- Failed or blocked scans retain prior confirmed findings unless independently invalidated. No automatic retry.
- Maintain one aggregated Repair while active findings exist. A successful empty scan, Clear Scan, selection clearing or ignoring the last active items removes the issue without deleting data.

## Session-local inventory and Ignore List

- Findings and last successful scan are RAM-only. Reload/restart starts unscanned, with no Orphanic Repair; Orphaned entities and Last scan are unknown.
- HA Store `entity_history_migrator.orphanic` (version 1) persists only Ignore List and backend storage identity. Load only a matching identity (hash of URL, organization and bucket). Ignore legacy cache fields.
- **Clear Scan:** clear inventory, timestamp, transient blocked/error status and issue; retain ignored IDs and history.
- **Clear selected until next scan:** remove selected active cached IDs; retain timestamp, other findings, ignored IDs and history. Reject stale selections or a running scan.
- Registry create/remove/rename invalidates results; ordinary metadata changes do not. Generation token and state lock reject stale in-flight results. Cache clearing does not request another scan.
- **Add to Ignore List:** persist selected active IDs; rollback on save failure. **Remove from Ignore List:** persist removal, update active findings and request a scan subject to gate/availability. Ignore is a detector filter, not an ownership decision.

Scan status reports scanning, blocked, error, complete or not_scanned. Blocked reflects the last refused/discarded request; the separate Blocked by Migrator diagnostic reports the current gate.

## Native Repairs and navigation

Orphanic diagnostics: Orphaned entities, Ignored entities, Last scan, Scan status, Scan, Clear Scan, Blocked by Migrator (reason).

- One **Orphanic — Resolve orphaned entity history** issue for active nonignored IDs.
- Root groups by domain (descending count); recursively group common prefixes of at least two IDs. Mixed levels provide Individual entities; skip redundant single-group levels. Wildcard Scope labels; groups are menu entries, not checkboxes.
- Select All (n) opens a flat checked list for the current scope; Back returns to the originating menu. New leaf lists start checked; stale or newly added IDs cannot inherit a prior selection. Labels show cached field-record counts (unknown if absent); navigation does not query DB.
- Leaf Actions: Clear selected until next scan (default), Add to Ignore List, Delete history of selected entities from DB, Back. Back accepts an empty selection. Submit applies clear/ignore directly; terminal notices use native Close.
- Delete shows a destructive warning (conditional ConstantSelector when supported, otherwise warning in dropdown) but Submit only reports unavailability. No deletion.
- Configure → Orphanic — Manage Ignore List uses the same `EntitySelectionFlow` navigation and direct Submit for removing selected ignored IDs.
- Shared TraceLog uses [Orphanic]. Unique IDs and registry IDs are retained; Recreate entity IDs is optional after checking device assignments.

## Planned deletion — not implemented

Provisional 0.10.x, after ownership revision. Execute explicitly selected IDs through shared Worker, with Migrator priority/global gate. Preserve warning and reviewed scope; revalidate storage identity, Registry, State Machine and eligibility immediately before deletion. Verify outcome and rescan.

Earlier proposals (per-entity continuation, stop on systemic failure, no automatic retry) require review against the new ownership model. Durability, recovery, queue persistence, pause/abort and approval semantics remain open. See [ROADMAP](../ROADMAP.md) for the applicable checkpoints.
