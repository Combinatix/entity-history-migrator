# Entity History Migrator

A custom integration for [Home Assistant](https://www.home-assistant.io/) that tracks entity lifecycle changes and helps reconcile historical data stored in InfluxDB.

**Current source version: 0.8.23 (feature branch; verified development baseline, not released)**  
**Status:** Active development. See [`TESTS.md`](TESTS.md) for the distinction between verified runtime behavior, static checks, and pending tests.

## What it does

- Tracks Home Assistant Entity Registry lifecycle events relevant to history ownership, including rename, deletion, and restore.
- Uses the configured Home Assistant InfluxDB v2 connection and the InfluxDB Flux API to inspect historical data.
- Maintains a lifecycle Timeline, processing Journal, and migration Ledger.
- Identifies history that can be attributed to a specific entity lifecycle interval.
- Presents Repairs issues when existing history conflicts with a renamed entity.
- Provides user-approved conflict actions such as Merge, Delete, Rename historical data (archive), and Ignore.
- Can offer a separate deleted-entity history decision when that option is enabled.

The integration uses lifecycle and Ledger evidence for ownership. In 0.8.23, conflict detection is limited to the analyzed migration windows; foreign or unknown target history outside these windows can escape detection. See [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) and the roadmap for the planned ownership revision.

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

- **Configure → General → Trace logging** — writes a shared trace log to `/config/entity_history_migrator.log`, with `[EHM]`, `[Migrator]` and `[Orphanic]` prefixes. Existing logging settings are retained. The EHM trace includes SETUP START/DONE and UNLOAD START/DONE (or FAILED on a false unload result), with monotonic elapsed times; Worker START/STOP remain separate. Use the native HA Reload config entry Action to benchmark callbacks without restarting Core. HA-managed background-task shutdown may extend beyond the unload callback.
- With Trace logging enabled, administrators can run the diagnostic Action `entity_history_migrator.run_test` in Developer Tools → Actions. Use `test: all` for the six synchronization tests or select an individual routine. Optional `hold_seconds: 10`, `concurrent_tasks: 2` apply to lock contention. Run while Migrator is idle. Results include PASS/FAIL/SKIP/ERROR, timings and individual details. The suite uses the real shared lock and a synthetic executor operation, not database writes. No history, Ledger, Timeline or Journal changes are made. Routine production lock acquisition/release lines are suppressed; waits, cancellation and abnormal releases remain visible. Synthetic tests retain detailed traces except the 200-operation stress test, which reports a summary. After FAIL/ERROR, remaining tests are SKIP. Disable Trace logging to remove the Action.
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
│   ├── EHM_Architecture_and_Ownership_Rules.md
│   ├── ORPHANIC_RECHECK.md
│   └── checkpoints/
├── scripts/
│   └── validate.py
├── CHANGELOG.md
├── CONTRIBUTING.md
├── README.md
├── ROADMAP.md
├── TESTS.md
└── hacs.json
```

## Development and validation

Run the repository's static validation script with Python 3.12 or newer:

```bash
python scripts/validate.py
```

It checks Python syntax, JSON validity, equality of `strings.json` and `translations/en.json`, and consistency between the manifest and Python version constants.

GitHub Actions runs validation and native Home Assistant compatibility checks on configured pushes and pull requests. The repository includes isolated regression tests.

This repository does **not** currently contain a full pytest or Home Assistant integration test suite. Manual runtime test coverage and outstanding checks are recorded in [`TESTS.md`](TESTS.md).

## Project documentation

- [ROADMAP.md](ROADMAP.md) — current milestones and planned features.
- [Architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md) — component responsibilities, implemented behavior and agreed planned rules (maintained in Czech).
- [CONTRIBUTING.md](CONTRIBUTING.md) — development, versioning, documentation and new-session handover conventions.
- [CHANGELOG.md](CHANGELOG.md) — version-by-version history.
- [TESTS.md](TESTS.md) — test evidence, failures and limitations.
- [Development checkpoints](docs/checkpoints/) — historical handover snapshots; the current applicable checkpoint is linked from ROADMAP.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — bugs, ideas and open design questions.

## Orphanic (read-only scanner)

Orphanic is an independent, read-only orphan detector. It compares physical Entity IDs returned by the configured database backend with the union of the current Home Assistant Entity Registry and live State Machine, dynamically on each scan. Its only database call is `HistoryBackend.list_physical_history()`; the Flux query lives exclusively in `backends/influxdb_flux.py`. The same Orphanic module can therefore work with future database/query-language backends implementing this method. Orphanic does **not** consult the migration Timeline, Journal, or Ledger.

- Open **Settings → Devices & services → Devices → Orphanic** and press the diagnostic **Scan** button to start a manual background scan.
- One **Orphanic** Repairs issue represents all currently detected nonignored IDs. Its primary menu groups entities by domain, ordered by orphan count.
- **Recheck again** queues a fresh full scan; a failed scan retains the last confirmed findings.
- Choosing a domain opens recursive common-prefix navigation (two or more IDs per group). Groups are menu items, never checkboxes. Mixed levels include **Individual entities (n)**; redundant single-group levels are skipped. Leaf levels show all Entity IDs checked initially and **Action** (Clear selected until next scan, Add to Ignore List, Delete history of selected entities from DB or ← Back). Delete history of selected entities from DB has a conditional plain-text destructive-operation warning using ConstantSelector on HA 2026.11+ (warning in the dropdown on older versions). Submit only shows an informational notice with the native Close button. **Add to Ignore List → Submit** saves immediately, without a confirmation step. Navigation Back returns one visible level. The same shared navigation module is used in Configure for Ignored entities.
- **Settings → Devices & services → Entity History Migrator → Configure → Orphanic — Manage Ignore List** uses the same recursive domain/prefix menus, checked leaf IDs and direct Submit to remove selected IDs from the Ignore List and request a new scan, without a confirmation step.
- Migrator and Orphanic are separate HA devices. Migrator diagnostics expose Queued, Completed, Skipped and Failed. Orphanic exposes Orphaned entities, Ignored entities, Last scan, Scan status, Scan and Clear Scan buttons and Blocked by Migrator (including its reason). Existing unique IDs and entity registry IDs are retained; use Recreate entity IDs if desired after checking device assignments.
- **Select All (n)** at the domain root and every grouped menu opens a flat, fully checked list of all IDs in that scope; Back returns to its originating menu. Both Repairs and Ignored entities show cached field-record counts in parentheses (unknown if unavailable), without querying the database during navigation.
- **No InfluxDB history is modified by Orphanic in 0.8.23.** Bulk deletion is explicitly deferred.

Clear Scan clears the session-local scan inventory and its Repair, not the Ignore List or database history. Registry lifecycle changes invalidate scan results. The global Migrator gate blocks scans during relevant unfinished work, conflicts, failed operations or open Migrator Repairs.

Findings and the persisted Ignore List are scoped to the configured backend storage identity (currently InfluxDB URL, organization and bucket). Scanning is manual, potentially expensive on large buckets, and does not run automatically at startup. Session-local findings reflect the last completed scan, not a live database subscription. Restart or reload discards findings and retains only the Ignore List.

For design and recheck constraints, see [`docs/ORPHANIC_RECHECK.md`](docs/ORPHANIC_RECHECK.md).

## License

Copyright 2026 Jiri Kosar, Licensed under the Apache License, Version 2.0.
