"""Native HA compatibility and import smoke tests for the 0.8.16 refactor.

Run with Home Assistant 2026.11.0 and the integration manifest dependency.
No HA instance, database connection, or history writes are required.
"""

from __future__ import annotations

import asyncio
import json
from importlib import import_module
from pathlib import Path
import sys
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from homeassistant.components.sensor import UNIT_CONVERTERS
from homeassistant.config_entries import ConfigEntries, SOURCE_IGNORE
from homeassistant.helpers import selector
from homeassistant.core import split_entity_id
from homeassistant.util import dt as dt_util, unit_conversion

from custom_components.entity_history_migrator import const, helpers
from custom_components.entity_history_migrator.enums import JournalStatus as Status, RepairDecision, WorkerInstruction
from custom_components.entity_history_migrator import repairs as dispatch
from custom_components.entity_history_migrator import sensor, button, binary_sensor, trace, worker
from custom_components.entity_history_migrator.backends import influxdb_flux as flux
from custom_components.entity_history_migrator.migrator.eventor import Eventor
from custom_components.entity_history_migrator.migrator import repairs, journal, timeline, manager as migrator_manager
from custom_components.entity_history_migrator.orphanic import manager, repairs as orphanic_repairs


def old_unit_classes(unit: str) -> set[str]:
    """The original 0.8.15 algorithm, retained only as a regression oracle."""
    classes: set[str] = set()
    base = unit_conversion.BaseUnitConverter
    for candidate in vars(unit_conversion).values():
        if (
            isinstance(candidate, type)
            and candidate is not base
            and issubclass(candidate, base)
            and unit in getattr(candidate, "VALID_UNITS", set())
        ):
            unit_class = getattr(candidate, "UNIT_CLASS", None)
            if isinstance(unit_class, str):
                classes.add(unit_class)
    return classes


def test_units():
    units = {unit for candidate in vars(unit_conversion).values()
             if isinstance(candidate, type)
             and issubclass(candidate, unit_conversion.BaseUnitConverter)
             and candidate is not unit_conversion.BaseUnitConverter
             for unit in getattr(candidate, "VALID_UNITS", set())}
    units.update(unit for converter in UNIT_CONVERTERS.values()
                 for unit in converter.VALID_UNITS)
    assert units
    for unit in units | {"", "__unknown_ehm_unit__"}:
        assert helpers.unit_classes(unit) == old_unit_classes(unit), unit
    assert helpers.unit_classes("__unknown_ehm_unit__") == set()
    assert repairs.unit_classes is helpers.unit_classes
    ambiguous = [unit for unit in units if len(old_unit_classes(unit)) > 1]
    print(f"PASS  All {len(units)} native units; {len(ambiguous)} ambiguous units")


async def test_conflict_repair():
    """Regression: a conflict with state/fallback or physical units must open."""
    from unittest.mock import patch

    label = repairs._physical_quantity_label
    assert label({}) == "Not identified"
    assert label({"source_units": ["state"], "target_units": ["state"]}) == "Not identified"
    assert label({"source_units": ["count"], "target_units": ["counts"]}) == "Count"
    # HA 2026.11 recognizes the same units for absolute temperatures and deltas.
    assert label({"source_units": ["°C"], "target_units": ["°F"]}) == "Temperature, Temperature delta"
    assert label({"source_units": ["°C"], "target_units": ["state"]}) == "Temperature, Temperature delta, Not identified"
    assert label({"source_units": ["unitless"], "target_units": ["no unit"]}) == "Not identified"

    current = {
        "old_entity_id": "counter.source", "new_entity_id": "counter.target",
        "source_units": ["state"], "target_units": ["state"],
        "current_unit_known": True, "current_unit": None,
        "source_records": 5, "unknown_target_records": 5,
        "source_measurements": 1, "unknown_target_measurements": 1,
    }
    backend = SimpleNamespace(storage_identity="test", history_time_bounds=lambda _: (None, None))
    async def executor(fn, *args):
        return fn(*args)
    flow = repairs.HistoryConflictRepairFlow()
    flow.hass = SimpleNamespace(async_add_executor_job=executor)
    with patch.object(flow, "_loaded_data", return_value=(None, None, backend)), \
         patch.object(flow, "_current_entry", return_value=current), \
         patch.object(flow, "async_show_menu", side_effect=lambda **kw: kw):
        menu = await flow.async_step_init()
        assert menu["menu_options"] == ["delete", "custom", "ignore"]
        placeholders = menu["description_placeholders"]
        assert placeholders["physical_quantity"] == "Not identified"
        assert placeholders["source_units"] == placeholders["target_units"] == "No unit"
        assert placeholders["source_records"] == placeholders["unknown_target_records"] == "5"
        assert "Merge is temporarily unavailable" in placeholders["merge_note"]
        assert "0.9.4-dev.1" not in placeholders["merge_note"]
    print("PASS  Conflict Repair unit labels and menu initialization (Merge disabled)")


def test_timestamps():
    original = dt_util.DEFAULT_TIME_ZONE
    try:
        dt_util.set_default_time_zone(ZoneInfo("Europe/Prague"))
        assert helpers.format_timestamp(None) == "—"
        assert helpers.format_timestamp("") == "—"
        assert helpers.format_timestamp("not a timestamp") == "Unavailable"
        assert helpers.format_timestamp("2026-02-31T12:00:00Z") == "Unavailable"
        assert helpers.format_timestamp(42) == "Unavailable"
        assert helpers.format_timestamp("2026-01-15T12:34:56Z") == "2026-01-15 13:34:56 CET"
        assert helpers.format_timestamp("2026-07-15T12:34:56Z") == "2026-07-15 14:34:56 CEST"
        assert helpers.format_timestamp("2026-10-25T02:30:00+02:00") == "2026-10-25 02:30:00 CEST"
        assert helpers.format_timestamp("2026-10-25T02:30:00+01:00") == "2026-10-25 02:30:00 CET"
        dt_util.set_default_time_zone(ZoneInfo("UTC"))
        assert helpers.format_timestamp("2026-07-15T12:34:56Z") == "2026-07-15 12:34:56 UTC"
    finally:
        dt_util.set_default_time_zone(original)
    assert repairs.format_timestamp is manager.format_timestamp is orphanic_repairs.format_timestamp is helpers.format_timestamp
    print("PASS  Timestamp formats, invalid inputs, CET/CEST and DST overlap")


def test_entity_ids():
    assert flux.split_entity_id is repairs.split_entity_id is split_entity_id
    for entity_id in ("sensor.esp_001_temperature", "switch.relay", "binary_sensor.door", "sun.sun"):
        assert split_entity_id(entity_id) == tuple(entity_id.split(".", 1))
    for bad in ("", "sensor", ".object", "sensor."):
        try:
            split_entity_id(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Native split accepted {bad!r}")
    print("PASS  Native Entity ID splitting and invalid ID rejection")


def test_config_entries():
    valid = {flux.CONF_API_VERSION: flux.API_VERSION_2, flux.CONF_URL: "http://example.invalid",
             flux.CONF_ORG: "org", flux.CONF_BUCKET: "bucket", flux.CONF_TOKEN: "token"}
    def entry(entry_id, data, disabled_by=None, source="user"):
        return SimpleNamespace(entry_id=entry_id, data=data, disabled_by=disabled_by, source=source)
    entries = [entry("valid", valid), entry("disabled", valid, disabled_by="user"),
               entry("old", {**valid, flux.CONF_API_VERSION: "1"}),
               entry("ignored", valid, source=SOURCE_IGNORE)]
    for key in (flux.CONF_URL, flux.CONF_ORG, flux.CONF_BUCKET, flux.CONF_TOKEN):
        entries.append(entry("missing_" + key, {k: v for k, v in valid.items() if k != key}))
        entries.append(entry("empty_" + key, {**valid, key: ""}))
    fake_entries = SimpleNamespace(_entries=SimpleNamespace(
        get_entries_for_domain=lambda domain: entries if domain == "influxdb" else []))
    fake_entries.async_entries = lambda *args, **kwargs: ConfigEntries.async_entries(fake_entries, *args, **kwargs)
    hass = SimpleNamespace(config_entries=fake_entries)
    old = [e for e in fake_entries.async_entries("influxdb")
           if e.disabled_by is None and e.data.get(flux.CONF_API_VERSION) == flux.API_VERSION_2
           and all(e.data.get(key) for key in (flux.CONF_URL, flux.CONF_ORG, flux.CONF_BUCKET, flux.CONF_TOKEN))]
    assert flux.home_assistant_influxdb_entries(hass) == old
    assert [e.entry_id for e in old] == ["valid", "ignored"]
    print("PASS  Native Config Entries filtering matches 0.8.15")


async def test_imports_and_identity():
    package = "custom_components.entity_history_migrator"
    component = ROOT / "custom_components" / "entity_history_migrator"
    for path in component.rglob("*.py"):
        parts = path.relative_to(component).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        import_module(package + ("." + name if name else ""))
    assert worker.TraceLog is trace.TraceLog
    assert trace._LOGGER.name == worker._LOGGER.name == package + ".engine.worker"
    assert migrator_manager._LOGGER.name == package + ".engine.manager"
    assert repairs._LOGGER.name == package + ".repairs"
    assert manager._LOGGER.name == orphanic_repairs._LOGGER.name == package + ".orphanic"
    assert journal._LOGGER.name == package + ".engine.journal"
    assert isinstance(await dispatch.async_create_fix_flow(None, "test", None), repairs.HistoryConflictRepairFlow)
    assert isinstance(await dispatch.async_create_fix_flow(None, "test", {"repair_type": "deletion"}), repairs.EntityDeletionRepairFlow)
    assert isinstance(await dispatch.async_create_fix_flow(None, "test", {"repair_type": "orphanic"}), orphanic_repairs.OrphanicRepairFlow)
    # The former two lazy caches must remain isolated per flow.
    a, b = repairs.HistoryConflictRepairFlow(), repairs.EntityDeletionRepairFlow()
    cache = repairs._history_cache(a)
    cache[("target", "sensor.test")] = (None, None)
    assert repairs._history_cache(a) is cache and repairs._history_cache(b) == {}
    assert repairs._history_cache(a) is not repairs._history_cache(b)
    records = [{"status": "conflict"}, {"status": "ready"}]
    mock_eventor = SimpleNamespace(current_entries=lambda: records)
    assert Eventor.current_conflicts(mock_eventor) == (records[0],)
    entry = SimpleNamespace(entry_id="test")
    fake_manager = SimpleNamespace()
    entities = [(sensor.MigratorCountSensor(entry, None, key, name, icon),
                 f"test_{key}", "test")
                for key, name, icon in sensor._SENSOR_DEFINITIONS]
    entities.extend((sensor.OrphanicCountSensor(entry, fake_manager, key, name, icon),
                     f"test_orphanic_{key}", "test_orphanic")
                    for key, name, icon in (("orphaned", "Orphaned entities", "mdi:database-alert"),
                                            ("ignored", "Ignored entities", "mdi:database-minus")))
    entities.extend((cls(entry, fake_manager), "test_orphanic_" + suffix, "test_orphanic")
                    for cls, suffix in ((sensor.OrphanicLastScanSensor, "last_scan"),
                                        (sensor.OrphanicStatusSensor, "scan_status"),
                                        (button.OrphanicScanButton, "scan"),
                                        (button.OrphanicClearScanButton, "clear_scan"),
                                        (binary_sensor.OrphanicBlockedSensor, "blocked_by_migrator")))
    assert len(entities) == 11
    for entity, unique_id, device_id in entities:
        assert entity.unique_id == unique_id
        assert entity.device_info["identifiers"] == {(const.DOMAIN, device_id)}
        assert entity.device_info["name"] == ("Migrator" if device_id == "test" else "Orphanic")
        assert entity.device_info["manufacturer"] == "Combinatix"
    assert const.DOMAIN == "entity_history_migrator"
    assert const.TIMELINE_STORAGE_KEY == "entity_history_migrator.timeline" and const.TIMELINE_STORAGE_VERSION == 1
    assert const.JOURNAL_STORAGE_KEY == "entity_history_migrator.journal" and const.JOURNAL_STORAGE_VERSION == 5
    assert manager._STORE_KEY == "entity_history_migrator.orphanic" and manager._STORE_VERSION == 1
    assert const.TRACE_LOG_FILENAME == "entity_history_migrator.log"
    assert flux._LEDGER_PREFIX == "_ehm_ledger_"  # Instance-specific naming is exercised by test_instance_ledger.
    assert repairs.ISSUE_PREFIX == "history_conflict_"
    assert repairs.DELETION_ISSUE_PREFIX == "entity_deleted_0_7_3_"
    assert repairs.DELETION_ISSUE_FAMILY == "entity_deleted_"
    assert manager._ISSUE_ID == "orphanic_detection"
    print("PASS  All component imports, Repair dispatch, per-flow caches, logger, entity/device and storage identities")


async def test_diagnostics_service():
    import voluptuous as vol
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError
    from unittest.mock import patch
    from custom_components.entity_history_migrator import diagnostics_tests as diagnostic

    from awesomeversion import AwesomeVersion, AwesomeVersionStrategy
    import yaml

    versions = ["0.9.4", "0.9.4.1", "0.9.4.2", "0.9.4.10", "0.9.5"]
    allowed = [AwesomeVersionStrategy.CALVER, AwesomeVersionStrategy.SEMVER,
               AwesomeVersionStrategy.SIMPLEVER, AwesomeVersionStrategy.BUILDVER,
               AwesomeVersionStrategy.PEP440]
    parsed = [AwesomeVersion(v, ensure_strategy=allowed) for v in versions]
    assert all(a < b for a, b in zip(parsed, parsed[1:]))
    manifest = json.loads(Path(const.__file__).with_name("manifest.json").read_text(encoding="utf-8"))
    assert const.VERSION == manifest["version"], "Runtime VERSION must match manifest"
    AwesomeVersion(const.VERSION, ensure_strategy=allowed)
    services = yaml.safe_load((ROOT / "custom_components/entity_history_migrator/services.yaml").read_text())
    options = services["run_test"]["fields"]["test"]["selector"]["select"]["options"]
    assert [option["value"] for option in options] == ["all", *diagnostic.TEST_NAMES]
    print("PASS  Native manifest-derived version, version ordering and diagnostic Action selector parity")

    schema = diagnostic.RUN_TEST_SCHEMA
    assert schema({"test": "lock_contention"}) == {
        "test": "lock_contention", "hold_seconds": 10, "concurrent_tasks": 2,
    }
    assert schema({"test": "lock_contention", "hold_seconds": 1.0,
                   "concurrent_tasks": 5.0})["concurrent_tasks"] == 5
    for invalid in ({"test": "exec"}, {"test": "lock_contention", "hold_seconds": 11},
                    {"test": "lock_contention", "concurrent_tasks": 1},
                    {"test": "lock_contention", "hold_seconds": 1.5},
                    {"test": "lock_contention", "code": "anything"}):
        try:
            schema(invalid)
        except vol.Invalid:
            pass
        else:
            raise AssertionError("Invalid diagnostics parameters accepted")

    # Real HA admin registration helper delegates to the service registry.
    registered = {}
    def register(domain, service, *args, **kwargs):
        registered[(domain, service)] = (args, kwargs)
    def remove(domain, service):
        del registered[(domain, service)]
    hass = SimpleNamespace(data={}, services=SimpleNamespace(
        async_register=register, async_remove=remove))
    with patch.object(diagnostic, "async_register_admin_service",
                      wraps=diagnostic.async_register_admin_service) as wrapped:
        unregister = diagnostic.async_register_diagnostics(hass, None)
        assert wrapped.call_args.kwargs["supports_response"] is SupportsResponse.OPTIONAL
    assert (const.DOMAIN, "run_test") in registered
    await unregister()
    assert not registered

    # Exercise the handler lifecycle with deterministic stand-ins, not live HA.
    handlers = {}
    def capture(hass, domain, name, handler, **kwargs):
        handlers[name] = handler
    hass.services.async_remove = lambda _, name: handlers.pop(name)
    entered = asyncio.Event()
    async def synthetic(*args):
        entered.set()
        await asyncio.Event().wait()
    with patch.object(diagnostic, "async_register_admin_service", capture), \
         patch.object(diagnostic, "async_run_diagnostics", synthetic):
        unregister = diagnostic.async_register_diagnostics(hass, None)
        handler = handlers["run_test"]
        call = SimpleNamespace(data=schema({"test": "lock_contention"}))
        running = asyncio.create_task(handler(call))
        await entered.wait()
        try:
            await handler(call)
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Parallel diagnostic accepted")
        await unregister()
        outcome = await asyncio.gather(running, return_exceptions=True)
        assert isinstance(outcome[0], asyncio.CancelledError)
        assert not handlers
    print("PASS  Diagnostics schema, native admin registration and unload lifecycle")

    # Run the same suite as Developer Tools with the real helpers and a real
    # executor thread, but no HA state, persistent stores or database.
    loop = asyncio.get_running_loop()
    hass.async_add_executor_job = lambda fn, *args: loop.run_in_executor(None, fn, *args)
    messages = []
    async def trace_write(message):
        messages.append(message)
    fake_trace = SimpleNamespace(async_write=trace_write)
    assert schema({"test": "all"})["test"] == "all"
    result = await diagnostic.async_run_diagnostics(hass, fake_trace, "all", 1, 5)
    assert result["result"] == "PASS", result
    assert result["passed"] == result["total"] == 1
    assert tuple(result["tests"]) == ("lock_contention",)
    assert not hass.data[f"{const.DOMAIN}.history_lock"].locked()
    # A failed live probe must propagate to the all-summary.
    async def failing(*args):
        return {"test": "lock_contention", "result": "FAIL", "reason": "intentional_test_failure"}
    with patch.object(diagnostic, "async_test_lock_contention", failing):
        result = await diagnostic.async_run_diagnostics(hass, fake_trace, "all", 1, 2)
    assert result["result"] == "FAIL" and result["failed"] == 1 and result["passed"] == 0
    assert result["tests"]["lock_contention"]["reason"] == "intentional_test_failure"
    async with helpers.async_history_operation(hass, None, "source=busy"):
        skipped = await diagnostic.async_run_diagnostics(hass, fake_trace, "all", 1, 2)
        assert skipped["result"] == "SKIP" and skipped["skipped"] == 1
    print("PASS  Runtime diagnostic probe, failure reporting and busy-lock skip")

    # Preserve the former suite's 22 other routines as CI-only tests.
    # Run them with the same production functions, synthetic HA interfaces
    # and real executor as before, but without the production Action runner.
    import diagnostic_routines as ci
    assert len(ci.CI_TEST_NAMES) == 22
    assert not set(ci.CI_TEST_NAMES) & set(diagnostic.TEST_NAMES)
    for name in ci.CI_TEST_NAMES:
        try:
            schema({"test": name})
        except vol.Invalid:
            pass
        else:
            raise AssertionError(f"CI-only routine exposed as a live Action: {name}")
        async with asyncio.timeout(35):
            details = await getattr(ci, f"async_test_{name}")(hass, fake_trace, f"source=CI action={name}")
        if name.startswith(("timeline_", "monitoring_", "orphanic_")):
            assert details["isolated"] is True
        if name == "lock_stress":
            assert details["operations"] == 200
        if name == "executor_cancellation":
            assert details["follower_after_executor"]
        assert not hass.data[f"{const.DOMAIN}.history_lock"].locked()
        print(f"PASS  CI-only diagnostic {name}")
    print("PASS  All 23 former diagnostic routines covered (1 live probe + 22 CI-only)")


def test_instance_ledger():
    from unittest.mock import patch, MagicMock

    settings = {"url": "http://example.invalid", "organization": "org",
                "bucket": "bucket", "token": "test", "verify_ssl": False}
    backend = flux.InfluxDBFluxBackend(settings, "a" * 32)
    assert backend.ledger_measurement == "_ehm_ledger_" + "a" * 32
    assert flux.InfluxDBFluxBackend(settings, "b" * 32).ledger_measurement != backend.ledger_measurement
    client = MagicMock()
    with patch.object(flux.InfluxDBFluxBackend, "_new_client", return_value=client), \
         patch.object(flux.InfluxDBFluxBackend, "_ledger_initialized", side_effect=[False, True]), \
         patch.object(flux.InfluxDBFluxBackend, "has_ledger_records", return_value=False):
        assert backend.initialize_ledger(True)
        point = client.write_api.return_value.write.call_args.kwargs["record"]
        assert point.to_line_protocol().startswith(backend.ledger_measurement + ",record_type=initialization initialized=2i ")
    client.reset_mock()
    with patch.object(flux.InfluxDBFluxBackend, "_new_client", return_value=client), \
         patch.object(flux.InfluxDBFluxBackend, "_ledger_initialized", return_value=True), \
         patch.object(flux.InfluxDBFluxBackend, "has_ledger_records", return_value=False):
        assert not backend.initialize_ledger(True)
        assert not backend.initialize_ledger(False)
        client.write_api.assert_not_called()
    with patch.object(flux.InfluxDBFluxBackend, "_ledger_initialized", return_value=False):
        try:
            backend.initialize_ledger(False)
        except ValueError:
            pass
        else:
            raise AssertionError("Missing instance Ledger marker accepted with local history")
    with patch.object(flux.InfluxDBFluxBackend, "_ledger_initialized", return_value=True), \
         patch.object(flux.InfluxDBFluxBackend, "has_ledger_records", return_value=True):
        try:
            backend.initialize_ledger(True)
        except ValueError:
            pass
        else:
            raise AssertionError("Existing Ledger audit rows adopted by fresh Timeline")
    with patch.object(flux.InfluxDBFluxBackend, "_new_client", return_value=client):
        client.query_api.return_value.query.return_value = []
        assert backend.list_ledger_entries_by_physical("counter.test") == []
        query = client.query_api.return_value.query.call_args.args[0]
        assert backend.ledger_measurement in query and 'r.physical_entity_id == "counter.test"' in query
        assert "_entity_history_migrator_meta" not in query
        assert backend.list_ledger_entries_by_segments({"a", "b"}) == []
        query = client.query_api.return_value.query.call_args.args[0]
        assert '(r.segment_id == "a" or r.segment_id == "b")' in query
        client.query_api.return_value.query.reset_mock()
        assert backend.list_ledger_entries_by_segments(set()) == []
        client.query_api.return_value.query.assert_not_called()
        client.query_api.return_value.query.return_value = [
            SimpleNamespace(records=[SimpleNamespace(
                values={"record_type": "initialization"}, get_value=lambda: 2)])]
        assert backend._ledger_initialized()
        query = client.query_api.return_value.query.call_args.args[0]
        assert backend.ledger_measurement in query and 'r._field == "initialized"' in query
        client.query_api.return_value.query.return_value = []
        assert not backend.has_ledger_records()
        assert 'r._field != "initialized"' in client.query_api.return_value.query.call_args.args[0]
    with patch.object(flux.InfluxDBFluxBackend, "_new_client", return_value=client), \
         patch.object(flux.InfluxDBFluxBackend, "_resolve_bucket_ids", return_value=("bucket-id", "org-id")):
        backend.copy_records("sensor.old", "sensor.new",
                             start="2026-01-01T00:00:00+00:00", stop="2026-01-01T01:00:00+00:00")
        query = client.query_api.return_value.query.call_args.args[0]
        assert 'r.domain == "sensor" and r.entity_id == "old"' in query
        assert 'set(key: "entity_id", value: "new")' in query
        assert "tagColumns" not in query
    print("PASS  Instance Ledger marker, fresh/reload safety, physical lookup and COPY query")


def test_verified_journal_store():
    from tempfile import TemporaryDirectory
    import json

    with TemporaryDirectory() as directory:
        path = Path(directory) / "journal"
        data = {"schema": const.JOURNAL_SCHEMA, "entries": [], "gap_checks": {}, "deletion_requests": []}
        store = SimpleNamespace(path=path, version=const.JOURNAL_STORAGE_VERSION,
                                minor_version=1, key=const.JOURNAL_STORAGE_KEY)
        envelope = {"version": store.version, "minor_version": 1, "key": store.key, "data": data}
        path.write_text(json.dumps(envelope), encoding="utf-8")
        journal.VerifiedJournalStore._verify_saved(store, data)
        path.write_text(json.dumps({**envelope, "data": {}}), encoding="utf-8")
        try:
            journal.VerifiedJournalStore._verify_saved(store, data)
        except OSError:
            pass
        else:
            raise AssertionError("Unverified Journal save accepted")
    print("PASS  Journal on-disk verification rejects stale envelope")


def test_reset_marker_identity():
    from unittest.mock import patch, MagicMock

    backend = flux.InfluxDBFluxBackend(
        {"url": "http://example.invalid", "organization": "org",
         "bucket": "bucket", "token": "test", "verify_ssl": False}, "a" * 32)
    client = MagicMock()
    def marker(name, operation="operation", owner="owner", event="event"):
        return SimpleNamespace(values={"record_type": "marker", "marker": name,
            "operation_id": operation, "registry_entry_id": owner, "timeline_event_id": event})
    with patch.object(flux.InfluxDBFluxBackend, "_new_client", return_value=client):
        for rows, valid in (
            ([marker("migration_started"), marker("migration_complete")], True),
            ([marker("migration_started"), marker("migration_complete", owner="other")], False),
            ([marker("deleted_keep_pending"), marker("deleted_keep_complete")], True),
            ([marker("deleted_keep_pending"), marker("deleted_keep_complete", operation="other")], False),
            ([marker("deleted_delete_pending"), marker("deleted_delete_complete"), marker("deletion_intent:segment")], True),
            ([marker("deletion_intent:segment")], False),
            ([marker("migration_started"), marker("migration_complete"), marker("source_delete_intent:segment", operation="other")], False),
            ([marker("migration_started"), marker("migration_started"), marker("migration_complete")], False),
            ([marker("deleted_keep_pending"), marker("deleted_keep_complete"),
              marker("deleted_delete_pending", operation="other"), marker("deleted_delete_complete", operation="other")], False),
        ):
            client.query_api.return_value.query.return_value = [SimpleNamespace(records=rows)]
            try:
                backend.assert_ledger_reset_safe()
            except ValueError:
                assert not valid, rows
            else:
                assert valid, rows
    print("PASS  Exact operation identity, duplicate and orphan intent reset guards")


def test_backend_signatures():
    from inspect import signature, isfunction
    from custom_components.entity_history_migrator.backends.base import HistoryBackend

    for name, method in vars(HistoryBackend).items():
        if not isfunction(method):
            continue
        actual = getattr(flux.InfluxDBFluxBackend, name)
        expected = signature(method)
        received = signature(actual)
        assert [(p.name, p.kind, p.default) for p in expected.parameters.values()] == [
            (p.name, p.kind, p.default) for p in received.parameters.values()], name
    signature(journal.ProcessingJournal.async_finish).bind(None, "revision", status="ready",
                                                           analyzed_at="timestamp", result={})
    print("PASS  Native backend signatures and Journal analysis binding")


async def test_deletion_review():
    from unittest.mock import patch, AsyncMock

    event = {"id": "deletion", "event_type": "delete"}
    trace_log = SimpleNamespace(async_write=AsyncMock())
    request = {"event_id": "deletion", "registry_entry_id": "owner",
               "decision": "delete", "operation_id": "operation", "approved": []}
    timeline_model = SimpleNamespace(lifecycle_events_through=lambda *args: [event],
                                     restoration_for_deletion=lambda _: None)
    entry = SimpleNamespace(options={const.CONF_CREATE_DELETION_REPAIR: True})
    async def executor(fn, *args):
        return fn(*args)
    async def changed(*args):
        raise worker.DeletionPlanChanged("approved count changed")
    async def failed(*args):
        raise OSError("backend failure")
    hass = SimpleNamespace(async_add_executor_job=executor)
    for evidence, state, status in (([], None, None), ([{}], "delete_pending", "review"),
                                     ([], "keep_pending", "review")):
        backend = SimpleNamespace(list_ledger_entries_by_operation=lambda _: evidence)
        j = SimpleNamespace(async_finish_deletion_request=AsyncMock())
        with patch.object(worker, "_async_run_write", changed), \
             patch.object(worker, "deletion_decision_state", return_value=state), \
             patch.object(worker, "async_create_deletion_issue") as issue:
            await worker._async_process_deletion_request(hass, entry, Eventor(timeline_model, j), backend, trace_log, request)
            j.async_finish_deletion_request.assert_awaited_once_with(request, status)
            issue.assert_called_once()
    request = {**request, "decision": "keep"}
    j = SimpleNamespace(async_finish_deletion_request=AsyncMock())
    with patch.object(worker, "_async_run_write", failed), \
         patch.object(worker, "async_create_deletion_issue") as issue:
        await worker._async_process_deletion_request(hass, entry, Eventor(timeline_model, j), backend, trace_log, request)
        j.async_finish_deletion_request.assert_awaited_once_with(request, "failed")
        issue.assert_called_once()
    print("PASS  Unstarted Delete re-review, interrupted approval protection and failed Keep Repair")


async def test_component_interfaces():
    """Validate persisted string compatibility, allowed decisions and execution boundaries."""
    from unittest.mock import patch, AsyncMock
    from custom_components.entity_history_migrator.migrator.ownership import OwnershipTimelineError

    assert {item.value for item in RepairDecision} == {"keep", "delete", "archive", "ignore", "merge"}
    assert {item.value for item in WorkerInstruction} == {
        "ready", "delete", "custom_target", "keep", "delete_history", "merge",
    }
    for enum in (RepairDecision, WorkerInstruction):
        for item in enum:
            assert enum(item.value) is item
            assert json.loads(json.dumps(item)) == item.value
        try:
            enum("unsupported")
        except ValueError:
            pass
        else:
            raise AssertionError("Unknown enum value accepted")

    # The native Repair menu maps decisions to exactly the existing Journal statuses.
    flow = repairs.HistoryConflictRepairFlow()
    flow.hass = SimpleNamespace()
    journal_model = SimpleNamespace(async_set_resolutions=AsyncMock(return_value=1))
    timeline_model = SimpleNamespace()
    with patch.object(flow, "_loaded_data", return_value=(None, Eventor(timeline_model, journal_model), None)), \
         patch.object(flow, "_current_entry", return_value={"timeline_event_id": "revision"}), \
         patch.object(flow, "async_create_entry", return_value="accepted"), \
         patch.object(repairs, "async_sync_conflict_issues"):
        for decision, status, target in (
            (RepairDecision.DELETE, Status.APPROVED_DELETE, None),
            (RepairDecision.ARCHIVE, Status.APPROVED_CUSTOM_TARGET, "sensor.archive"),
            (RepairDecision.IGNORE, Status.IGNORED, None),
        ):
            assert await flow._async_resolve(decision, custom_target_entity_id=target) == "accepted"
            journal_model.async_set_resolutions.assert_awaited_with(
                ["revision"], status, timeline_model, custom_target_entity_id=target,
            )
        journal_model.async_set_resolutions.reset_mock()
        for decision in (RepairDecision.KEEP, RepairDecision.MERGE, "unsupported"):
            try:
                await flow._async_resolve(decision)
            except ValueError:
                pass
            else:
                raise AssertionError("Unsupported conflict decision accepted")
        journal_model.async_set_resolutions.assert_not_awaited()

    event = {"id": "deletion", "event_type": "delete"}
    request = {"event_id": "deletion", "registry_entry_id": "owner",
               "decision": "delete", "operation_id": "operation", "approved": []}
    hass, backend = SimpleNamespace(), SimpleNamespace()
    with patch.object(worker, "_async_run_write", AsyncMock()) as write:
        await worker.async_execute_deletion(hass, backend, event, request, WorkerInstruction.DELETE_HISTORY)
        write.assert_awaited_once_with(hass, worker.delete_deletion_history, backend, event, [], "operation")
        write.reset_mock()
        await worker.async_execute_deletion(hass, backend, event, {**request, "decision": "keep"},
                                            WorkerInstruction.KEEP_HISTORY)
        write.assert_awaited_once_with(hass, worker.keep_deletion_history, backend, event, "operation")
        write.reset_mock()
        for decision, instruction in (
            ("delete", WorkerInstruction.KEEP_HISTORY),
            ("keep", WorkerInstruction.DELETE_HISTORY),
            ("unknown", WorkerInstruction.KEEP_HISTORY),
            ("delete", WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE),
            ("delete", WorkerInstruction.MERGE),
            ("keep", "unknown"),
        ):
            try:
                await worker.async_execute_deletion(hass, backend, event, {**request, "decision": decision}, instruction)
            except worker.WriteVerificationError:
                pass
            else:
                raise AssertionError("Invalid or mismatched deletion instruction executed")
        write.assert_not_awaited()

    # Worker maps each previously approved deletion decision to an execution instruction.
    timeline_model = SimpleNamespace(lifecycle_events_through=lambda *args: [event])
    entry = SimpleNamespace(options={})
    journal_model = SimpleNamespace(async_finish_deletion_request=AsyncMock())
    trace_log = SimpleNamespace(async_write=AsyncMock())
    with patch.object(worker, "async_execute_deletion", AsyncMock()) as execute, \
         patch.object(worker, "async_remove_deletion_issue"):
        for decision, instruction in (("delete", WorkerInstruction.DELETE_HISTORY),
                                      ("keep", WorkerInstruction.KEEP_HISTORY)):
            admitted = {**request, "decision": decision}
            await worker._async_process_deletion_request(hass, entry, Eventor(timeline_model, journal_model), backend, trace_log, admitted)
            execute.assert_awaited_with(hass, backend, event, admitted, instruction)
            journal_model.async_finish_deletion_request.assert_awaited_with(admitted, None)
        execute.reset_mock()
        admitted = {**request, "decision": "unknown"}
        await worker._async_process_deletion_request(hass, entry, Eventor(timeline_model, journal_model), backend, trace_log, admitted)
        execute.assert_not_awaited()
        journal_model.async_finish_deletion_request.assert_awaited_with(admitted, "failed")

    # Persisted deletion records are admitted only for Keep/Delete; invalid
    # stored decisions block load rather than being silently reinterpreted.
    model = journal.ProcessingJournal.__new__(journal.ProcessingJournal)
    record = {**request, "module": "migrator", "storage_identity": "test", "status": "queued"}
    payload = {"schema": const.JOURNAL_SCHEMA, "entries": [], "gap_checks": {}, "deletion_requests": []}
    model._store = SimpleNamespace(async_load=AsyncMock())
    for decision in ("keep", "delete"):
        model._store.async_load.return_value = json.loads(json.dumps(
            {**payload, "deletion_requests": [{**record, "decision": decision}]}))
        await model.async_load()
        assert model._deletion_requests[0]["decision"] == decision
        assert type(model._deletion_requests[0]["decision"]) is str
    for decision in ("archive", "ignore", "merge", "unknown", None):
        model._store.async_load.return_value = {**payload, "deletion_requests": [{**record, "decision": decision}]}
        try:
            await model.async_load()
        except ValueError as err:
            assert "deletion decision" in str(err)
        else:
            raise AssertionError("Invalid persisted deletion decision accepted")

    # Invalid lifecycle and valid deleted lifecycle use the same domain exception.
    first = {"id": "start", "registry_entry_id": "owner", "event_type": "create",
             "entity_id": "sensor.a", "event_timestamp": "2026-01-01T00:00:00+00:00"}
    deleted = {**first, "id": "end", "event_type": "delete",
               "event_timestamp": "2026-01-01T01:00:00+00:00"}
    for events in ((), (first, deleted)):
        for check in (worker._derive_intervals,
                      lambda facts: migrator_manager.MigratorManager._run_analysis(backend, facts, [], None, False)):
            try:
                check(events)
            except OwnershipTimelineError:
                pass
            else:
                raise AssertionError("Invalid or deleted migration lifecycle accepted")
    # An ownership exception must still be a permanent failure, never a retry.
    journal_model = SimpleNamespace(async_mark_failed=AsyncMock(), async_mark_retry=AsyncMock(),
                                    entries=lambda ids: ())
    timeline_model = SimpleNamespace(event_ids=lambda kinds, owner: set(), monitoring_healthy=True, lifecycle_events_through=lambda *args: (first, deleted))
    async def executor(fn, *args):
        return fn(*args)
    hass = SimpleNamespace(states=SimpleNamespace(get=lambda _: None), async_add_executor_job=executor)
    backend = SimpleNamespace(backend_type="fake", target_name="isolated")
    coordinator = migrator_manager.MigratorManager(
        hass, entry, Eventor(timeline_model, journal_model), backend, trace_log, create_deletion_repair=False,
    )
    with patch.object(migrator_manager, "_claimed_job_current", return_value=True), \
         patch.object(migrator_manager, "_async_run_write", AsyncMock(return_value=[])), \
         patch.object(migrator_manager, "async_sync_conflict_issues"):
        await coordinator._async_process_analysis({"registry_entry_id": "owner",
                                                   "timeline_event_id": "end", "attempts": 1})
    journal_model.async_mark_failed.assert_awaited_once()
    assert "OwnershipTimelineError:" in journal_model.async_mark_failed.await_args.args[1]
    journal_model.async_mark_retry.assert_not_awaited()
    print("PASS  Shared decisions/instructions, persisted string compatibility, fail-closed execution and ownership exceptions")


async def test_migrator_manager_dispatch():
    """Exercise independent loops, existing write priority and real shared locking."""
    from unittest.mock import AsyncMock, patch

    calls = []
    hass = SimpleNamespace(data={})
    entry = SimpleNamespace(options={})
    model = SimpleNamespace(monitoring_healthy=True, monitoring_closing=False,
                            event_by_id=lambda _: {"event_type": "rename"})
    backend = SimpleNamespace(write_enabled=True, backend_type="fake",
                              target_name="isolated", storage_identity="test")
    trace_log = SimpleNamespace(async_write=AsyncMock())
    jobs = {action: {"timeline_event_id": action, "write_operation": action, "registry_entry_id": "owner"}
            for action in ("archive", "conflict_delete", "ready")}
    decision = {"event_id": "delete", "status": "queued", "registry_entry_id": "owner"}
    pending = {"timeline_event_id": "analysis", "registry_entry_id": "owner"}
    selected = list(jobs)
    deletion_pending = True
    active_write = False
    analysis_done = asyncio.Event()
    entered_write = asyncio.Event()
    release_write = asyncio.Event()

    async def claim(action, timeline_model):
        nonlocal active_write
        assert timeline_model is model
        if selected and selected[0] == action:
            selected.pop(0)
            active_write = True
            return jobs[action]
        return None

    def next_deletion(identity):
        assert identity == "test"
        return decision if deletion_pending else None

    async def claim_analysis(delay, timeline_model):
        assert not selected and not deletion_pending and not active_write
        assert timeline_model is model
        return pending if not analysis_done.is_set() else None

    j = SimpleNamespace(
        healthy=True,
        diagnostic_delays=None,
        async_claim_custom_target_for_write=lambda t: claim("archive", t),
        async_claim_delete_for_write=lambda t: claim("conflict_delete", t),
        async_claim_ready_for_write=lambda t: claim("ready", t),
        next_deletion_request=next_deletion,
        deletion_request=lambda identity, event: decision,
        has_write_work=lambda *args: bool(selected or deletion_pending or active_write),
        async_claim_next=claim_analysis,
    )
    eventor = Eventor(model, j)
    first = migrator_manager.MigratorManager(
        hass, entry, eventor, backend, trace_log, create_deletion_repair=False,
    )
    second = migrator_manager.MigratorManager(
        hass, entry, eventor, backend, trace_log, create_deletion_repair=False,
    )

    async def execute(h, store, trace_model, b, job, action):
        nonlocal active_write
        assert h is hass and store is eventor and b is backend
        assert hass.data[f"{const.DOMAIN}.worker_lock"].locked()
        assert job is jobs[action]
        async with helpers.async_history_operation(hass, trace_log, "test write"):
            calls.append(action)
            if action == "archive":
                entered_write.set()
                await release_write.wait()
            active_write = False

    async def deletion(h, e, store, b, tr, request):
        nonlocal deletion_pending
        assert request is decision
        assert hass.data[f"{const.DOMAIN}.history_lock"].locked()
        deletion_pending = False
        calls.append("delete")

    async def analysis(job):
        assert job is pending
        assert hass.data[f"{const.DOMAIN}.history_lock"].locked()
        assert hass.data[f"{const.DOMAIN}.manager_lock"].locked()
        calls.append("analysis")
        analysis_done.set()

    with patch.object(worker, "async_execute_claimed_write", execute), \
         patch.object(worker, "_async_process_deletion_request", deletion), \
         patch.object(worker, "async_sync_conflict_issues"), \
         patch.object(worker, "INTER_JOB_DELAY", 0), \
         patch.object(worker, "WORKER_POLL_INTERVAL", 0), \
         patch.object(migrator_manager, "INTER_JOB_DELAY", 0), \
         patch.object(migrator_manager, "WORKER_POLL_INTERVAL", 0), \
         patch.object(first, "_async_process_analysis", analysis):
        w = asyncio.create_task(worker.async_worker(hass, entry, eventor, backend, trace_log))
        a = asyncio.create_task(first.async_run())
        try:
            await asyncio.wait_for(entered_write.wait(), 2)
            await asyncio.sleep(0)
            assert calls == ["archive"] and not analysis_done.is_set()
            release_write.set()
            await asyncio.wait_for(analysis_done.wait(), 2)
            assert calls == ["archive", "conflict_delete", "ready", "delete", "analysis"]
        finally:
            for task in (w, a):
                task.cancel()
            await asyncio.gather(w, a, return_exceptions=True)

    for name in ("worker_lock", "manager_lock", "history_lock"):
        assert not hass.data[f"{const.DOMAIN}.{name}"].locked()
    assert model.monitoring_healthy

    # Reload must not start another instance of either loop while its predecessor holds the lock.
    for name, run, module, method in (
        ("manager_lock", second.async_run, second, "_async_processing_loop"),
        ("worker_lock", lambda: worker.async_worker(hass, entry, eventor, backend, trace_log),
         worker, "_async_worker"),
    ):
        entered = asyncio.Event()
        async def loop(*args):
            entered.set()
        lock = hass.data[f"{const.DOMAIN}.{name}"]
        with patch.object(module, method, loop):
            async with lock:
                task = asyncio.create_task(run())
                await asyncio.sleep(0)
                assert not entered.is_set()
            await asyncio.wait_for(task, 2)
            assert entered.is_set() and hass.data[f"{const.DOMAIN}.{name}"] is lock

    # The real admission predicate must not defer on non-executable conflicts,
    # disabled Merge, no-source or obsolete revisions.
    j_real = journal.ProcessingJournal.__new__(journal.ProcessingJournal)
    j_real._deletion_requests = []
    latest = SimpleNamespace(current_rename_revision=lambda owner: "current")
    row = {"registry_entry_id": "owner", "timeline_event_id": "current",
           "source_records": 1, "unknown_target_records": 1, "custom_target_entity_id": "sensor.archive"}
    for status in (Status.READY, Status.APPROVED_DELETE, Status.APPROVED_CUSTOM_TARGET,
                   Status.MIGRATING, Status.CONFLICT, Status.PENDING,
                   Status.APPROVED_MERGE, Status.NO_SOURCE):
        j_real._entries = [{**row, "status": status}]
        expected = status in (Status.READY, Status.APPROVED_DELETE,
                              Status.APPROVED_CUSTOM_TARGET, Status.MIGRATING)
        assert j_real.has_write_work(latest, True, "test") == expected
        assert not j_real.has_write_work(latest, False, "test")
    j_real._entries = [{**row, "status": Status.READY, "timeline_event_id": "old"}]
    assert not j_real.has_write_work(latest, True, "test")
    j_real._deletion_requests = [{"storage_identity": "test", "status": "queued"}]
    assert j_real.has_write_work(latest, False, "test")

    classify = migrator_manager.MigratorManager._classify
    assert classify({"source_records": 1, "unknown_target_records": 0}) == Status.READY
    assert classify({"source_records": 0, "unknown_target_records": 1}) == Status.CONFLICT
    assert classify({"source_records": 0, "unknown_target_records": 0}) == Status.NO_SOURCE
    print("PASS  Independent Manager and Worker loops, write priority, shared history lock and reload guards")


async def test_e2e_settling_scope():
    """Only allocated test identities get shorter settling; normal retry gates remain."""
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock

    j = journal.ProcessingJournal.__new__(journal.ProcessingJournal)
    j._lock = asyncio.Lock()
    j._gap_checks = {}
    j._deletion_requests = []
    j._async_save_locked = AsyncMock()
    now = datetime.now(UTC)
    timeline_model = SimpleNamespace(current_rename_revision=lambda owner: owner)
    def row(owner, age, status=Status.PENDING, retry_at=None):
        return {"registry_entry_id": owner, "timeline_event_id": owner,
                "rename_timestamp": (now - timedelta(seconds=age)).isoformat(),
                "status": status, "attempts": 0, "last_error": None, "next_retry_at": retry_at}
    j._entries = [row("ordinary", 10), row("rapid", 1.5), row("fixture", 1.5),
                  row("retry", 10, Status.RETRY, (now + timedelta(seconds=60)).isoformat())]
    j.diagnostic_delays = {"rapid": const.E2E_RAPID_SETTLING_DELAY,
                           "fixture": const.E2E_SETTLING_DELAY, "retry": const.E2E_SETTLING_DELAY}
    def event_by_id(owner):
        record = next(item for item in j._entries if item["registry_entry_id"] == owner)
        return {"id": owner, "registry_entry_id": owner, "event_type": "rename",
                "event_timestamp": record["rename_timestamp"], "entity_id": "counter.new",
                "previous_entity_id": "counter.old"}
    timeline_model.event_by_id = event_by_id
    claimed = await j.async_claim_next(60, timeline_model)
    assert claimed["registry_entry_id"] == "fixture"
    j._entries = [entry for entry in j._entries if entry["registry_entry_id"] != "fixture"]
    assert await j.async_claim_next(60, timeline_model) is None
    j.diagnostic_delays = None
    assert await j.async_claim_next(60, timeline_model) is None
    print("PASS  Fixture-only E2E settling, ordinary delay and retry protection")


async def test_e2e_recording_barrier():
    """Incomplete field batches must never become the immutable history prefix."""
    from collections import Counter
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock, patch
    from custom_components.entity_history_migrator import diagnostics_e2e as e2e

    now = datetime.now(UTC)
    ns = e2e.timestamp_ns(now.isoformat())
    point = {"measurement": "state", "time": now,
             "fields": {"value": 301.0, "step": 1.0, "friendly_name_str": "Fixture"}}
    value = ("state", ns, (), "value", "float", 301.0)
    step = ("state", ns, (), "step", "float", 1.0)
    name = ("state", ns, (), "friendly_name_str", "str", "Fixture")
    partial = Counter({value: 1})
    complete = partial + Counter({step: 1, name: 1})
    expected = e2e.point_fields(point)
    assert not expected <= e2e.recorded_fields(partial)
    assert expected <= e2e.recorded_fields(complete)
    assert not expected <= e2e.recorded_fields(complete - Counter({step: 1}))
    assert not expected <= e2e.recorded_fields(partial + Counter({step: 3}))
    assert not expected <= e2e.recorded_fields(
        partial + Counter({step: 1, ("state", ns + 1000, (), name[3], name[4], name[5]): 1}))

    suite = e2e.LiveSuite.__new__(e2e.LiveSuite)
    alias = "counter.fixture"
    suite.aliases = {alias}
    suite.influx_runtime = SimpleNamespace(event_to_json=lambda event: point)
    suite.pending_records = {}
    suite.recording_error = None
    suite.capture_recording(SimpleNamespace(data={"entity_id": "counter.other", "new_state": object()}))
    assert not suite.pending_records
    suite.capture_recording(SimpleNamespace(data={"entity_id": alias, "new_state": None}))
    assert not suite.pending_records
    suite.capture_recording(SimpleNamespace(data={"entity_id": alias, "new_state": object()}))
    assert suite.pending_records == {alias: expected}
    suite.snapshot = AsyncMock(side_effect=[partial, complete])
    suite.log = AsyncMock()
    with patch.object(e2e, "E2E_POLL_INTERVAL", 0):
        result = await suite.recorded_snapshot(alias, values={301}, required=True)
    assert result == complete and suite.snapshot.await_count == 2
    assert not suite.pending_records
    assert not e2e.same_history_prefix(partial, complete)
    assert e2e.same_history_prefix(complete, complete)
    print("PASS  Live E2E waits for every native field record, including delayed attributes")


async def test_live_e2e_admission():
    from collections import Counter
    from unittest.mock import patch, AsyncMock
    import voluptuous as vol
    import yaml
    from custom_components.entity_history_migrator import diagnostics_e2e as e2e
    from custom_components.entity_history_migrator import diagnostics_tests as diagnostic

    services = yaml.safe_load((ROOT / "custom_components/entity_history_migrator/services.yaml").read_text())
    options = services["run_e2e"]["fields"]["test"]["selector"]["select"]["options"]
    expected_groups = {
        "migrator.rename": (
            "migration_rename", "migration_repeated_rename",
            "migration_rename_back", "migration_rapid_rename",
        ),
        "migrator.delete": ("migration_delete", "migration_keep"),
        "migrator.restore": ("migration_restore", "migration_restore_rename"),
        "orphanic.scan": ("orphanic_scan", "orphanic_invalidation"),
        "orphanic.ignore": ("orphanic_ignore",),
        "orphanic.clear": ("orphanic_clear", "orphanic_clear_selected"),
        "orphanic.restore": ("orphanic_restore",),
    }
    assert e2e.E2E_GROUPS == expected_groups
    assert [option["value"] for option in options] == ["all", *expected_groups]
    all_names = tuple(name for group in expected_groups.values() for name in group)
    assert e2e.E2E_TEST_NAMES == all_names and len(set(all_names)) == 14
    for test in ("all", *expected_groups):
        assert e2e.E2E_SCHEMA({"test": test, "confirm_test_writes": True}) == {
            "test": test, "confirm_test_writes": True,
        }
    for invalid in ({"test": "all"}, {"test": "all", "confirm_test_writes": False},
                    {"test": "all", "confirm_test_writes": 1},
                    {"test": "unknown", "confirm_test_writes": True},
                    {"test": "migration_rename", "confirm_test_writes": True},
                    {"test": "all", "confirm_test_writes": True, "entity_id": "counter.real"}):
        try:
            e2e.E2E_SCHEMA(invalid)
        except vol.Invalid:
            pass
        else:
            raise AssertionError("Invalid E2E request admitted")
    t0, t1, t2 = "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:01+00:00", "2026-01-01T00:00:02+00:00"
    record = ("state", e2e.timestamp_ns(t1), (), "value", "float", 101.0)
    snapshot = Counter({record: 1})
    plan = [{"start": t1, "stop": t2, "record_count": 1}]
    assert e2e.snapshot_covers(snapshot, plan)
    assert not e2e.snapshot_covers(snapshot, [{"start": t0, "stop": t1, "record_count": 1}])
    assert not e2e.snapshot_covers(snapshot, plan * 2)
    assert not e2e.snapshot_covers(snapshot, [{**plan[0], "record_count": 2}])
    assert e2e.snapshot_covers(Counter(), [])
    assert e2e.same_history_prefix(snapshot, snapshot)
    extra = ("state", e2e.timestamp_ns(t2), (), "value", "float", 102.0)
    assert e2e.same_history_prefix(snapshot, snapshot + Counter({extra: 1}))
    assert not e2e.same_history_prefix(snapshot, Counter({record: 2}))
    assert not e2e.same_history_prefix(snapshot, Counter())
    suite = e2e.LiveSuite.__new__(e2e.LiveSuite)
    suite.manager = SimpleNamespace(record_counts={"counter.a": 1, "counter.b": 2},
                                    ignored_ids=["counter.b"])
    assert suite.active_ids() == {"counter.a"}

    # Exercise the actual grouped runner with inert scenarios: no HA/DB writes.
    trace = SimpleNamespace(async_write=AsyncMock())
    calls = []
    suites = []
    failure = None
    timing_journal = SimpleNamespace(diagnostic_delays=None)
    timing_entry = SimpleNamespace(entry_id="fixture")
    timing_hass = SimpleNamespace(data={const.DOMAIN: {"fixture": {"eventor": timing_journal}}})

    def fake_suite(*args):
        aliases = {f"counter.fixture_{len(suites)}"}

        async def scenario(name):
            assert timing_journal.diagnostic_delays is not None
            timing_journal.diagnostic_delays[name] = 1
            calls.append(name)
            if failure is not None and name == "migration_repeated_rename":
                raise failure
            return {"fixtures": 1, "cleanup_verified": True, "aliases": sorted(aliases)}

        stub = SimpleNamespace(scenario=scenario, aliases=aliases)
        suites.append(stub)
        return stub

    with patch.object(e2e, "LiveSuite", side_effect=fake_suite):
        for test, names in (*expected_groups.items(), ("all", all_names)):
            calls.clear()
            suites.clear()
            result = await e2e.async_run_e2e(timing_hass, timing_entry, trace, test)
            assert timing_journal.diagnostic_delays is None
            assert result["test"] == test and result["run_id"]
            assert tuple(calls) == tuple(result["tests"]) == names
            assert len(suites) == len(names)
            assert result["result"] == "PASS" and result["total"] == result["passed"] == len(names)
            assert result["failed"] == result["skipped"] == result["errors"] == 0
            assert all(row["cleanup_verified"] for row in result["tests"].values())

        for failure, status in (
            (e2e.E2EFailure("fixture failure"), "FAIL"),
            (e2e.E2ESkip("fixture skip"), "SKIP"),
            (RuntimeError("fixture error"), "ERROR"),
        ):
            calls.clear()
            suites.clear()
            result = await e2e.async_run_e2e(timing_hass, timing_entry, trace, "migrator.rename")
            assert timing_journal.diagnostic_delays is None
            assert result["result"] == status and result["passed"] == 1
            assert calls == list(expected_groups["migrator.rename"][:2])
            row = result["tests"]["migration_repeated_rename"]
            assert row["result"] == status and row["cleanup_verified"] is False
            assert row["retained_aliases"] == sorted(suites[1].aliases)
            assert result["tests"]["migration_rename_back"]["result"] == "SKIP"
            assert result["tests"]["migration_rapid_rename"]["result"] == "SKIP"

        failure = asyncio.CancelledError()
        calls.clear()
        suites.clear()
        try:
            await e2e.async_run_e2e(timing_hass, timing_entry, trace, "migrator.rename")
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Cancellation not propagated")
        assert timing_journal.diagnostic_delays is None
        assert calls == list(expected_groups["migrator.rename"][:2])
        assert any("CANCELLED" in call.args[0] and "fixtures_retained=True" in call.args[0]
                   for call in trace.async_write.await_args_list)

    handlers = {}
    def capture(hass, domain, name, handler, **kwargs):
        handlers[name] = handler
    hass = SimpleNamespace(data={}, services=SimpleNamespace(async_remove=lambda _, name: handlers.pop(name)))
    entered = asyncio.Event()
    async def fake_run(*args):
        entered.set()
        await asyncio.Event().wait()
    with patch.object(diagnostic, "async_register_admin_service", capture), patch.object(e2e, "async_run_e2e", fake_run):
        unregister = diagnostic.async_register_diagnostics(hass, None, entry=SimpleNamespace(entry_id="fixture"))
        assert set(handlers) == {"run_test", "run_e2e"}
        running = asyncio.create_task(handlers["run_e2e"](SimpleNamespace(data={"test":"all", "confirm_test_writes":True})))
        await entered.wait()
        try:
            await handlers["run_test"](SimpleNamespace(data={"test":"all", "hold_seconds":1, "concurrent_tasks":2}))
        except Exception as err:
            from homeassistant.exceptions import HomeAssistantError
            assert isinstance(err, HomeAssistantError)
        else:
            raise AssertionError("Concurrent live diagnostic admitted")
        await unregister()
        outcome = await asyncio.gather(running, return_exceptions=True)
        assert isinstance(outcome[0], asyncio.CancelledError) and not handlers
    print("PASS  Seven E2E groups, all 14 scenarios, fail-stop/cancellation, schema, exact half-open coverage and shared admission/unload")


if __name__ == "__main__":
    test_instance_ledger()
    test_verified_journal_store()
    test_reset_marker_identity()
    test_backend_signatures()
    asyncio.run(test_deletion_review())
    asyncio.run(test_component_interfaces())
    asyncio.run(test_migrator_manager_dispatch())
    test_units()
    asyncio.run(test_conflict_repair())
    test_timestamps()
    test_entity_ids()
    test_config_entries()
    # Verify the exact native selector contract on pinned HA, not a stub.
    connection_selector = selector.TextSelector(selector.TextSelectorConfig(
        multiline=True, read_only=True,
    ))
    assert connection_selector.serialize() == {
        "selector": {"text": connection_selector.config}
    }
    assert connection_selector.config["multiline"] is True
    assert connection_selector.config["read_only"] is True
    print("PASS  Native read-only multiline connection selector")
    asyncio.run(test_imports_and_identity())

    asyncio.run(test_diagnostics_service())

    asyncio.run(test_e2e_settling_scope())
    asyncio.run(test_e2e_recording_barrier())
    asyncio.run(test_live_e2e_admission())
