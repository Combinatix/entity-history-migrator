# Entity History Migrator

A [Home Assistant](https://www.home-assistant.io/) integration that automatically renames historical data in InfluxDB when an entity ID changes.

Keep historical data connected to the same entity after a rename, instead of leaving its earlier measurements under the old Entity ID.

**Current source version: 0.8.23 (development baseline, not released).**

## Features

### Migrator

- Automatically migrates proven historical data after an entity is renamed.
- Uses native Home Assistant Repairs to resolve history conflicts: Merge, Delete, Rename historical data (archive), or Ignore.
- Offers a Keep/Delete decision for historical data when an entity is deleted, if enabled.

Current conflict detection is limited to the analyzed migration windows. Foreign or unknown target history outside these windows can escape detection. See [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2).

### Orphanic

- Detects stored history whose Entity ID no longer exists in Home Assistant.
- Provides a manual scan, an aggregated Repairs issue and a persistent Ignore List.
- **Read-only in 0.8.23:** actual Orphanic history deletion is not implemented.

Open **Settings → Devices & services → Devices → Orphanic** and press **Scan**. Review findings in Repairs. Use **Recheck again** for a fresh scan or **Clear Scan** to clear findings without affecting database history or ignored entities. Migrator work or unresolved Repairs may block scanning. Restart or reload clears scan findings but retains the Ignore List.

## Requirements

- Home Assistant with exactly one enabled InfluxDB v2 integration connection.
- Credentials permitting access to the configured organization and bucket, including the operations you intend to use.

EHM reuses the Home Assistant InfluxDB configuration; no additional token is required. Home Assistant installs the Python dependency declared in the manifest.

## Installation

1. Copy the `custom_components/entity_history_migrator` directory into `/config/custom_components/` in Home Assistant.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add Integration**.
4. Search for **Entity History Migrator** and follow the setup flow.

Manual installation is supported. The repository has not been submitted to or independently validated by HACS.

For an upgrade involving a changed module layout, remove the previous integration directory before copying the replacement. Do not remove Home Assistant `.storage` files.

## Configuration

- **Configure → General** — inherited connection information and optional Trace logging to `/config/entity_history_migrator.log`.
- **Configure → Migrator** — rename settling delay (0–3600 seconds, default 60) and optional deletion Repairs.
- **Configure → Orphanic — Manage Ignore List** — remove ignored Entity IDs and request a fresh scan.

See [architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md) for diagnostic Actions and [Orphanic](docs/ORPHANIC.md) for scan and navigation details.

## Data safety

**Migrator can modify and delete historical records in InfluxDB.**

- Back up the target bucket before using migration actions.
- Test first against a dedicated disposable bucket.
- Review Entity IDs, counts, units and time ranges in Repairs before confirming an operation.

Merge is offered only when the integration considers the physical quantities and units compatible. Delete and archive require confirmation. Successful validation does not guarantee that a particular database operation is safe. See [TESTS.md](TESTS.md) for verified behavior, known failures and outstanding runtime checks.

## Project documentation

- [Architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md) — technical architecture and behavior.
- [Orphanic](docs/ORPHANIC.md) — scanner, cache, Ignore List and Repairs.
- [ROADMAP.md](ROADMAP.md) — planned milestones.
- [CONTRIBUTING.md](CONTRIBUTING.md) — development and validation.
- [CHANGELOG.md](CHANGELOG.md) — version history.
- [TESTS.md](TESTS.md) — test register.
- [Development checkpoints](docs/checkpoints/) — historical handovers.
- [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — bugs and ideas.

## License

Copyright 2026 Jiri Kosar, Licensed under the Apache License, Version 2.0.
