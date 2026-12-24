# Entity History Migrator

A [Home Assistant](https://www.home-assistant.io/) integration that migrates InfluxDB history when an Entity ID changes.

**Current version: 0.9.5.19 — development build, not a public release.**

Eventor A2 provides targeted history and request queries and coordinates offline access to Timeline and Journal. Upgrading from 0.9.5.18 keeps both files and requires no metadata reset.

## Features

- **Migrator:** automatic migration of proven owned history after a rename, native Repairs for detected conflicts (Delete, Archive or Ignore), and optional Keep/Delete decisions for deleted entities.
- **Orphanic:** read-only detection of history without a corresponding Registry or State Machine entity, manual Scan, aggregated Repairs and a persistent Ignore List.

Merge and Orphanic history deletion are disabled. History conflicts outside the analyzed migration windows may go undetected ([Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2)).

Create, Rename, Delete and Restore now enter one persistent queue. The Manager picks them up on its normal polling cycle. A deletion notice can therefore take a few seconds to appear.

## Installation and configuration

**Advanced Reset.** When incompatible metadata includes identifiable unresolved migrations, open the EHM Repair to review them. Check the risk acknowledgement and select **Submit** to start backup and reset immediately. Close the dialog before submitting to keep the metadata. This cannot repair already partial copies, duplicates or orphaned records. Pending deletions and unsafe or mismatched evidence still block reset.

**Development storage change.** This build requires Journal v5. Test on a fresh isolated HA instance and bucket. A v4 Journal blocks startup. There is no automatic conversion. The optional reset affects Timeline, Journal, Monitoring and the instance Ledger together. It removes active ownership evidence, leaving earlier history Unknown. Before any such decision, resolve outstanding work on the old build and back up HA and the full database independently. See the [reset procedure](docs/DEVELOPER_GUIDE.md#094--shared-journal-and-storage-schema-validation).

Requires one enabled Home Assistant InfluxDB v2 config entry at setup, with suitable access to its organization and bucket. EHM reuses the linked connection.

1. Copy `custom_components/entity_history_migrator` into `/config/custom_components/`.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add Integration → Entity History Migrator**.

Manual installation only; HACS publication and compatibility have not been independently validated. For replacement installations, back up first and ensure there is no interrupted operation. Replace the integration directory, not HA storage or history.

Use **Configure → Settings** for migration delay, deletion Repairs and Trace logging. Use the **Orphanic** device's **Scan** button to inspect orphaned history; review findings in Repairs. Clear Scan does not delete history.

## Data safety

**Migrator modifies and can delete history in InfluxDB.** Test in a disposable bucket and make an independent backup before enabling writes. Review the approved scope and counts before confirming a Repair. Displayed first/last timestamps describe the alias's history, not necessarily the affected write intervals.

Compatible metadata is retained. Incompatible metadata blocks setup; never reset stores merely to upgrade. See [storage admission and reset](docs/DEVELOPER_GUIDE.md#094--shared-journal-and-storage-schema-validation) before any explicitly approved reset. Migration count verification is not proof of exact data equality.

Administrator E2E diagnostics offer seven groups covering fourteen existing scenarios, plus All. Run them only in a backed-up disposable environment; long runs may still exceed the frontend response timeout. See [TESTS.md](TESTS.md) for verified behavior and remaining limitations.

## Documentation

- [Developer Guide](docs/DEVELOPER_GUIDE.md) — technical reference and [diagnostic Actions](docs/DEVELOPER_GUIDE.md#diagnostic-tests).
- [CONTRIBUTING.md](CONTRIBUTING.md) — development policy; [AGENTS.md](AGENTS.md) — AI entry point.
- [ROADMAP.md](ROADMAP.md) — milestones; [CHANGELOG.md](CHANGELOG.md) — version history.
- [TESTS.md](TESTS.md) — test evidence; [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) — known issues.

## License

Copyright 2026 Jiri Kosar, Licensed under the Apache License, Version 2.0.
