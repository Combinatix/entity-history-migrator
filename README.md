# Entity History Migrator

A custom integration for [Home Assistant](https://www.home-assistant.io/) that tracks entity lifecycle changes and helps reconcile historical data stored in InfluxDB.

**Current source version: 0.8.18 (feature branch; test build, not released)**  
**Status:** Active development. See [`TESTS.md`](TESTS.md) for the distinction between verified runtime behavior, static checks, and pending tests.

## What it does

- Tracks Home Assistant Entity Registry lifecycle events relevant to history ownership, including rename, deletion, and restore.
- Uses the configured Home Assistant InfluxDB v2 connection and the InfluxDB Flux API to inspect historical data.
- Maintains a lifecycle Timeline, processing Journal, and migration Ledger.
- Identifies history that can be attributed to a specific entity lifecycle interval.
- Presents Repairs issues when existing history conflicts with a renamed entity.
- Provides user-approved conflict actions such as Merge, Delete, Rename historical data (archive), and Ignore.
- Can offer a separate deleted-entity history decision when that option is enabled.

The integration uses lifecycle and Ledger evidence for ownership. In 0.8.18, conflict detection is limited to the analyzed migration windows; foreign or unknown target history outside these windows can escape detection. See [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) and the roadmap for the planned ownership revision.

## Requirements

- Home Assistant.
- The Home Assistant **InfluxDB** integration configured for an InfluxDB v2 connection.
- Exactly one enabled Home Assistant InfluxDB v2 connection available to this integration. The config flow aborts if none or more than one are found.
- The configured credentials must be able to access the selected organization and bucket.

The integration reuses the existing Home Assistant InfluxDB configuration. It does not ask the user to enter or duplicate the InfluxDB token.

The Python dependency `influxdb-client==1.50.0` is declared in `manifest.json` and is installed by Home Assistant.

## Installation

### Manual installation

1. Copy the `custom_components/entity_history_migrator` directory from this repository into your Home Assistant configuration directory:
   ```text
   /config/custom_components/entity_history_migrator/
   ```
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add Integration**.
4. Search for **Entity History Migrator** and follow the setup flow.

The repository uses the standard `custom_components` layout. A `hacs.json` metadata file is included, but this repository has not been submitted to or independently validated by HACS.

## Configuration options

The initial setup asks for a settling delay after a rename (0–3600 seconds; default 60 seconds).

The integration options also include:

- **Configure → General → Trace logging** — writes a shared trace log to `/config/entity_history_migrator.log`, with `[EHM]`, `[Migrator]` and `[Orphanic]` prefixes. Existing logging settings are retained.
- **Configure → Migrator** — settling delay and **Create a Repair issue when an entity is deleted**.
- **Configure → Orphanic — Manage Ignore List** — opens the independent Ignore List without saving other settings edits.

## Data safety

**This integration can modify and delete historical records in InfluxDB.**

- Back up the target bucket before using migration actions.
- Initially test against a separate, disposable InfluxDB bucket.
- Review the counts, Entity IDs, units, and time ranges shown in Repairs before confirming an operation.
- Do not treat a successful static validation or a previous test as proof that a new database operation is safe in your installation.

Merge is offered only when the integration considers the physical quantities and units compatible. Delete and archive operations have their own confirmation flows.

## Repository layout

```text
.
├── .github/workflows/validate.yml
├── custom_components/
│   └── entity_history_migrator/
├── docs/
│   └── ORPHANIK_RECHECK.md
├── scripts/
│   └── validate.py
├── CHANGELOG.md
├── CONTRIBUTING.md
├── README.md
├── TESTS.md
└── hacs.json
```

## Development and validation

Run the repository's static validation script with Python 3.12 or newer:

```bash
python scripts/validate.py
```

It checks Python syntax, JSON validity, equality of `strings.json` and `translations/en.json`, and consistency between the manifest and Python version constants.

GitHub Actions runs the same checks on pushes and pull requests.

This repository does **not** currently contain a full pytest or Home Assistant integration test suite. Manual runtime test coverage and outstanding checks are recorded in [`TESTS.md`](TESTS.md).

## Roadmap note

- **0.9.x:** revise history ownership and resolve [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2): database-only authoritative Ledger, Worker as the sole Ledger writer, conflict detection on Create/Rename/Restore, existing Repair flows, compatibility and regression testing.
- **0.10.x (provisional):** implement and validate actual Orphanic history deletion using the shared Worker with Migrator priority, after the ownership revision.
- **1.0.0:** first stable public release after both Migrator ownership and Orphanic Deletion are implemented and verified.
- **1.x:** maintenance and incremental improvements.
- **2.0.0:** Reference Inspector, a separate module and device for detecting and repairing broken Entity ID references after renames. Not required for 1.0.0.

The [current ownership-revision checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) records the agreed direction, verified baseline and open design questions. The [previous 0.8.18 checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) remains a historical reference; its former 0.9.x Orphanic Deletion plan is deferred to 0.10.x and must be reviewed against the revised Ledger. No 0.9.x implementation or new build has been approved.

## Orphanic (0.8.18 test build)

Orphanic is an independent, read-only orphan detector. It compares physical Entity IDs returned by the configured database backend with the union of the current Home Assistant Entity Registry and live State Machine, dynamically on each scan. Its only database call is `HistoryBackend.list_physical_history()`; the Flux query lives exclusively in `backends/influxdb_flux.py`. The same Orphanic module can therefore work with future database/query-language backends implementing this method. Orphanic does **not** consult the migration Timeline, Journal, or Ledger.

- Open **Settings → Devices & services → Devices → Orphanic** and press the diagnostic **Scan** button to start a manual background scan.
- One **Orphanic** Repairs issue represents all currently detected nonignored IDs. Its primary menu groups entities by domain, ordered by orphan count.
- **Recheck again** queues a fresh full scan; a failed scan retains the last confirmed findings.
- Choosing a domain opens recursive common-prefix navigation (two or more IDs per group). Groups are menu items, never checkboxes. Mixed levels include **Individual entities (n)**; redundant single-group levels are skipped. Leaf levels show all Entity IDs checked initially and **Action** (Clear selected until next scan, Add to Ignore List, Delete history of selected entities from DB or ← Back). Delete history of selected entities from DB has a conditional plain-text destructive-operation warning using ConstantSelector on HA 2026.11+ (warning in the dropdown on older versions). Submit only shows an informational notice with the native Close button. **Add to Ignore List → Submit** saves immediately, without a confirmation step. Navigation Back returns one visible level. The same shared navigation module is used in Configure for Ignored entities.
- **Settings → Devices & services → Entity History Migrator → Configure → Orphanic — Manage Ignore List** uses the same recursive domain/prefix menus, checked leaf IDs and direct Submit to remove selected IDs from the Ignore List and request a new scan, without a confirmation step.
- Diagnostics expose **Orphanic Orphaned entities**, **Orphanic Ignored entities**, **Orphanic Last scan**, and **Orphanic Scan status**. Migrator diagnostic names use the `Migrator` prefix. Existing unique IDs and entity registry IDs are retained.
- **Select All (n)** at the domain root and every grouped menu opens a flat, fully checked list of all IDs in that scope; Back returns to its originating menu. Both Repairs and Ignored entities show cached field-record counts in parentheses (unknown if unavailable), without querying the database during navigation.
- **No InfluxDB history is modified by Orphanic in 0.8.18.** Bulk deletion is explicitly deferred.

All results are scoped to the current InfluxDB URL, organization, and bucket. Scanning is manual, potentially expensive on large buckets, and does not run automatically at startup. Session-local findings reflect the last completed scan, not a live database subscription. Restart or reload discards findings and retains only the Ignore List.

For design and recheck constraints, see [`docs/ORPHANIC_RECHECK.md`](docs/ORPHANIC_RECHECK.md).

## License

Copyright 2026 Jiri Kosar, Licensed under the Apache License, Version 2.0.


### 0.8.11 scope

EHM is the integration, Migrator and Orphanic are functional modules, and Worker is the executor. The Worker, migration algorithms, persistent formats, file locations, and scan scheduling are unchanged in 0.8.11. Global scan blocking / failed-state handling remains undecided. Source reorganization remains deferred; Orphanic Delete and common execution were planned for 0.9.0 at that stage (superseded by the current roadmap: 0.10.x).

### 0.8.11 UI changes

Migrator and Orphanic are separate HA devices within one integration. Existing unique IDs are preserved; use Recreate entity IDs if desired after checking device assignments. Configure uses three native sections in a single form. Clear issue until next scan clears the entire persisted Orphanic cache (not Ignore List, last scan timestamp or InfluxDB history); the count refreshes on its normal polling interval. The action is unavailable during an ongoing scan. A subsequent scan can recreate the issue.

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
