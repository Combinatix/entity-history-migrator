# Entity History Migrator

A [Home Assistant](https://www.home-assistant.io/) integration that automatically renames historical data in InfluxDB when an Entity ID changes, keeping its history under the new ID.

**Current source version: 0.9.5.5 (independent ownership diagnostic verification, not a public release).**

## Features

### Migrator

- Migrates history within recorded ownership intervals after a rename.
- Records Create, Rename, Delete, Restore and initial observations of existing entities. Monitoring sessions and a persistent heartbeat delimit unobserved gaps; only Known intervals enter automatic migration plans. Unknown intervals are retained for later conflict resolution, not automatically migrated or deleted. Pre-baseline history is not automatically owned; broader conflicts remain under development.
- Uses native Home Assistant Repairs to resolve history conflicts: Delete, Rename historical data (archive), or Ignore. Merge is disabled in this development build; the new ownership decision policy remains deferred.
- Offers a Keep/Delete decision for historical data when an entity is deleted, if enabled.

The new administrator-only `entity_history_migrator.analyze_ownership` diagnostic Action is available when Trace logging is enabled. It inspects all stored history of an exact physical Entity ID relative to a Registry Entry ID (inferred from the current Registry if omitted). It reports the original ownership boundaries, actual field and measurement counts, closed-interval status, retained empty Ledger and closed Known scopes, start/end timestamps, elapsed analysis time and logical database read calls. The Action independently counts the complete physical alias before and after OA and reports the total comparison in verification; a changed database total is inconclusive, never a pass. It does not change data, ownership, or Repairs. The new analysis is not yet used by automatic migrations.

Current conflict detection is limited to the analyzed migration windows. Foreign or unknown target history outside these windows can escape detection. See [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2).

### Orphanic

- Detects stored history whose Entity ID is absent from both the Entity Registry and State Machine.
- Provides a manual scan, an aggregated Repairs issue and a persistent Ignore List.
- **Read-only in 0.9.4:** actual Orphanic history deletion is not implemented.

Open **Settings → Devices & services → Devices → Orphanic → Scan**. Review findings in Repairs. **Recheck again** rescans; **Clear Scan** clears only the scan results. Migrator work or unresolved Repairs can block scans. Reload or restart clears results but retains the Ignore List.

## Requirements

- At installation, exactly one enabled Home Assistant InfluxDB v2 config entry with URL, organization, bucket and token.
- Credentials permitting access to the configured organization and bucket, including the operations you intend to use.

EHM links to the existing InfluxDB config entry and reuses its token. Home Assistant installs the declared Python dependency.

## Installation

1. Copy the `custom_components/entity_history_migrator` directory into `/config/custom_components/` in Home Assistant.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add Integration**.
4. Search for **Entity History Migrator** and follow the setup flow.

Manual installation is supported. The repository has not been submitted to or independently validated by HACS.

For an upgrade involving a changed module layout, remove the previous integration directory before copying the replacement. Do not remove Home Assistant `.storage` files. The development-only 0.9.3 cutover requires the explicitly approved manual reset of EHM Timeline, Journal and Monitoring, with the old active Ledger ignored, as described in the [Developer Guide](docs/DEVELOPER_GUIDE.md#093--instance-ledger-cutover). Preserve entity history, archived Ledger measurements, HA instance ID and Orphanic Ignore List. This is not a general upgrade procedure.

**0.9.4 through 0.9.4.3 require Journal schema 4 and Ledger schema 2.** No metadata reset is needed when upgrading from valid dev.2–dev.4 metadata. Timeline, Monitoring and Orphanic retain schema 1. Incompatible older metadata blocks setup and exposes a native EHM Reset Repair where a safe reset can be established. Review the exact scope, make an independent database backup, then explicitly confirm backup/reset. The affected metadata is backed up under `/config/ehm_metadata_backups/`; the active instance Ledger only may be removed, never entity history or other Ledgers. The coordinated ownership reset preserves the Orphanic Ignore List. Future schemas, unresolved operations and missing/corrupt ownership evidence require manual recovery. Development acceptance in an isolated environment is still required; no production upgrade is implied.

## Configuration

- **Configure → Settings → General** — inherited connection information and optional Trace logging to `/config/entity_history_migrator.log`.
- **Configure → Settings → Migrator** — rename settling delay (0–3600 seconds, default 60) and optional deletion Repairs.
- **Configure → Orphanic — Manage Ignore List** — remove ignored Entity IDs; a scan is requested subject to the gate.

See the [Developer Guide](docs/DEVELOPER_GUIDE.md) for [diagnostic Actions](docs/DEVELOPER_GUIDE.md#diagnostic-tests) and [Orphanic](docs/DEVELOPER_GUIDE.md#orphanic) behavior.

## Data safety

**Migrator can modify and delete historical records in InfluxDB.**

- Back up the target bucket before using migration actions.
- Test first against a dedicated disposable bucket.
- Review Entity IDs, counts, units and time ranges in Repairs before confirming an operation.

Merge eligibility includes a unit check (unitless current entities are exempt). Delete and archive require confirmation. Migration verifies record counts, not full data equality. Validation does not guarantee database-operation safety. See [TESTS.md](TESTS.md) for verified behavior, known failures and outstanding runtime checks.

## Project documentation

- [Developer Guide](docs/DEVELOPER_GUIDE.md) — source structure, architecture, Migrator, Orphanic, backend and planned design.
- [ROADMAP.md](ROADMAP.md) — planned milestones.
- [CONTRIBUTING.md](CONTRIBUTING.md) — development and validation.
- [CHANGELOG.md](CHANGELOG.md) — version history.
- [TESTS.md](TESTS.md) — test register.
- [Development checkpoints](docs/checkpoints/) — historical handovers.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — bugs and ideas.

## License

Copyright 2026 Jiri Kosar, Licensed under the Apache License, Version 2.0.
