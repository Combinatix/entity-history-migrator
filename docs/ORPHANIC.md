# Orphanic — scanner and orphaned history management

**Current implemented baseline:** 0.8.23 (feature branch, not released). This is the authoritative detailed specification of Orphanic. The original 0.7.12 Orphanik per-issue Recheck proposal is superseded by this aggregated model. Historical implementation changes remain in [CHANGELOG](../CHANGELOG.md); test evidence and incomplete acceptance in [TESTS](../TESTS.md). Architecture and future milestones are governed by [architecture and ownership rules](EHM_Architecture_and_Ownership_Rules.md) and [ROADMAP](../ROADMAP.md).

## Definition and boundaries

An orphaned physical Entity ID is present in the configured history bucket as a physical domain/entity_id pair but absent from both the current Home Assistant Entity Registry and live State Machine. This is a snapshot observation, not proof of deletion or ownership. Orphanic does not use Timeline, Journal, Ledger or previous migration decisions to classify an orphan. The shared Migrator gate is a separate safety precondition, not part of orphan classification.

Orphanic shares the configured HistoryBackend and calls its read-only list_physical_history() method. Flux queries stay in the InfluxDB backend; counts are field records, and first/last timestamps are actual stored timestamps. No historical COPY, DELETE or Ledger writes are initiated by Orphanic in 0.8.23. Scanner runs independently of Worker.

## Manual scan and Recheck again

- Use the **Scan** diagnostic button on the separate Orphanic HA device, or **Recheck again** in the single aggregated Repairs issue.
- A recheck requests a fresh full database inventory, not a change to an issue based on old findings. Compare dynamically with current Registry and State Machine after the database query.
- No automatic startup or periodic scan, and no overlapping scans. A database failure or gate refusal must not be interpreted as a successful empty inventory or close a valid previous issue; independent lifecycle/cache invalidation is allowed.
- Global **Blocked by Migrator** gate: unfinished/current failed or conflicting migrations, open Migrator Repairs, queued/review/failed deletion decisions and transient lifecycle recording. Check before querying and again before publication. Discard invalidated or blocked results. No automatic retry.
- A successful scan with zero nonignored orphans closes the aggregated issue. Clear Scan, explicit selection clearing and ignoring may also remove the issue when no active items remain, without claiming that the physical history disappeared.

## Session-local inventory and Ignore List

- Since 0.8.15, findings and last successful scan are RAM only. Restart or reload begins with empty inventory, not_scanned and no Orphanic Repair. Orphaned entities and Last scan are unknown before a successful scan.
- Persist only Ignore List and storage identity using the existing HA Store key/version. Ignore legacy persisted cache fields. Scope to backend.storage_identity (currently URL, organization, bucket); never mix distinct backends.
- Clear Scan clears the entire cached inventory, timestamp, transient blocked/error status and issue; retain Ignore List and all database data.
- **Clear selected until next scan** is first/default action; remove exactly the selected active cached IDs. Retain the timestamp and other cached findings, Ignore List and DB history. Reject stale or running-scan selections.
- Registry create/remove/actual Entity ID changes invalidate scan findings; ordinary metadata updates do not. Generation token and state lock reject stale in-flight results. Cache clearing does not automatically request a scan.
- Adding IDs to Ignore List persists only the selected current IDs, without another confirmation. Removing ignored IDs requests a new scan, subject to the gate. Ignore is a detector filter, not an ownership transfer or deletion decision.

## Native Repairs and navigation

- Separate HA devices Migrator and Orphanic; Orphanic diagnostics: Orphaned entities, Ignored entities, Last scan, Scan status, Scan, Clear Scan and Blocked by Migrator (reason).
- One issue **Orphanic — Resolve orphaned entity history**, representing active nonignored IDs.
- Root groups by domain (descending count); recursively group common prefixes of at least two IDs. Mixed levels provide Individual entities; redundant single-group levels are skipped. Scope labels use wildcards. Groups are native menu entries, not selectable checkboxes.
- Select All (n) at root and grouped menus opens a flat list of IDs in scope, prechecked; Back returns to the originating menu. Leaf IDs initially checked. Cached field-record counts in labels, unknown if unavailable; no DB query for navigation.
- Leaf Actions: Clear selected until next scan; Add to Ignore List; Delete history of selected entities from DB; Back. Back does not require selected IDs. Terminal notices use native Close.
- Delete displays the destructive warning (ConstantSelector on supported HA, dropdown fallback) and only the not-implemented notice. It cannot change history.
- Configure → Orphanic — Manage Ignore List uses the same EntitySelectionFlow navigation, preselection, Select All and direct Submit for removing selected ignored IDs.
- Settings and shared TraceLog remain unchanged; Orphanic traces use [Orphanic] prefix. Existing unique IDs and entity registry IDs are retained; use Recreate entity IDs only if desired after checking device assignments.

## Planned deletion — not implemented

Orphanic Deletion is provisionally planned for 0.10.x after the 0.9.x ownership revision. Preserve explicit selected IDs, existing warning and shared Worker coordination with Migrator priority/global gate. Recheck storage identity, Registry, State Machine and eligibility immediately before each deletion; verify exact deletion scope and outcome, rescan, and never rely on stale open flows. The original plan proposed per-entity continuation, systemic-failure stop and no automatic retry; validate these choices against the new ownership model and explicitly settle durability, recovery and approval rules before implementation. No authority to implement or release is implied by this note.

Use the current handover and ownership checkpoint linked from [ROADMAP](../ROADMAP.md), not historical release numbers in old proposals.
