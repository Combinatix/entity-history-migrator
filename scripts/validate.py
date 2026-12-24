#!/usr/bin/env python3
"""Run lightweight static checks for the repository."""

from __future__ import annotations

import ast
import json
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "entity_history_migrator"


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_no_duplicate_keys,
    )


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)
    print(f"PASS  {message}")


def main() -> int:
    required = [
        COMPONENT / "__init__.py",
        COMPONENT / "manifest.json",
        COMPONENT / "const.py",
        COMPONENT / "strings.json",
        COMPONENT / "translations" / "en.json",
    ]
    for path in required:
        check(path.is_file(), f"required file exists: {path.relative_to(ROOT)}")

    manifest_path = COMPONENT / "manifest.json"
    strings_path = COMPONENT / "strings.json"
    translation_path = COMPONENT / "translations" / "en.json"

    manifest = load_json(manifest_path)
    load_json(strings_path)
    load_json(translation_path)
    load_json(ROOT / "hacs.json")
    check(True, "all repository JSON files parse without duplicate keys")

    check(
        strings_path.read_bytes() == translation_path.read_bytes(),
        "strings.json and translations/en.json are byte-identical",
    )

    domain = manifest.get("domain")
    check(
        domain == COMPONENT.name,
        "manifest domain matches the custom component directory",
    )

    version = manifest.get("version")
    check(isinstance(version, str) and bool(version), "manifest declares a nonempty version")
    const_path = COMPONENT / "const.py"
    const_text = const_path.read_text(encoding="utf-8")

    # Execute the actual constants module with only its HA dependency stubbed.
    ha_stub = ModuleType("homeassistant")
    ha_const_stub = ModuleType("homeassistant.const")
    ha_const_stub.Platform = SimpleNamespace(SENSOR="sensor", BUTTON="button",
                                            BINARY_SENSOR="binary_sensor")
    ha_stub.const = ha_const_stub
    with patch.dict(sys.modules, {"homeassistant": ha_stub, "homeassistant.const": ha_const_stub}):
        check(runpy.run_path(str(const_path))["VERSION"] == version,
              "Runtime VERSION is read from the repository manifest")
        with TemporaryDirectory() as directory:
            isolated = Path(directory)
            isolated_const = isolated / "const.py"
            isolated_const.write_text(const_text, encoding="utf-8")
            isolated_manifest = isolated / "manifest.json"
            # Vary only the manifest; both imports must reflect its actual value.
            for test_version in ("91.2.3.4", "91.2.3.5"):
                isolated_manifest.write_text(
                    json.dumps({**manifest, "version": test_version}), encoding="utf-8"
                )
                check(runpy.run_path(str(isolated_const))["VERSION"] == test_version,
                      f"Unchanged constants module reads replacement manifest version {test_version}")

    repairs_text = (COMPONENT / "migrator" / "repairs.py").read_text(encoding="utf-8")
    helpers_text = (COMPONENT / "helpers.py").read_text(encoding="utf-8")
    dispatch_text = (COMPONENT / "repairs.py").read_text(encoding="utf-8")
    trace_text = (COMPONENT / "trace.py").read_text(encoding="utf-8")
    check(
        'def format_timestamp(' in helpers_text
        and 'dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z")' in helpers_text
        and "from ..helpers import format_timestamp, unit_classes" in repairs_text,
        "Repairs timestamp formatter uses HA local timezone and consistent display format",
    )
    check(
        '"start": format_timestamp(str(summary["start"]))' in repairs_text
        and '"stop": format_timestamp(str(summary["stop"]))' in repairs_text,
        "deletion range start/stop use the shared Repairs timestamp formatter",
    )
    check(
        "format_timestamp(first)" in repairs_text
        and "format_timestamp(last)" in repairs_text,
        "first/last-seen values use the shared Repairs timestamp formatter",
    )

    manager_text = (COMPONENT / "orphanic" / "manager.py").read_text(encoding="utf-8")
    orphanic_repairs_text = (COMPONENT / "orphanic" / "repairs.py").read_text(encoding="utf-8")
    orphanic_text = manager_text + "\n" + orphanic_repairs_text
    navigation_text = (COMPONENT / "entity_navigation.py").read_text(encoding="utf-8")
    base_text = (COMPONENT / "backends" / "base.py").read_text(encoding="utf-8")
    flux_text = (COMPONENT / "backends" / "influxdb_flux.py").read_text(encoding="utf-8")
    integration_text = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
    migrator_text = (COMPONENT / "migrator" / "manager.py").read_text(encoding="utf-8")
    check(
        "def list_physical_history(" in base_text
        and "def list_physical_history(" in flux_text
        and "self._backend.list_physical_history" in orphanic_text
        and "scan_gate=_orphanic_scan_gate" in integration_text
        and "return migrator.blocking_reason(registry_changes_in_progress)" in integration_text
        and "return blocking_reason(" in migrator_text
        and "if registry_changes_in_progress or self._eventor.has_pending_lifecycle(" in migrator_text
        and "self._storage_identity = backend.storage_identity" in orphanic_text
        and "InfluxDBClient" not in orphanic_text
        and "query_api" not in orphanic_text
        and "_inventory_query" not in orphanic_text,
        "Orphanic uses only the database-neutral HistoryBackend inventory API",
    )
    check(
        "base |> map(fn: (r) => ({ r with _value: 1 }))" in flux_text
        and 'count(column: "_value")' in flux_text
        and 'rename(columns: {_value: "record_count"})' in flux_text
        and 'count(column: "_time")' not in flux_text,
        "InfluxDB Flux backend counts numeric samples, never time columns",
    )

    orphanic_flow = load_json(strings_path)["issues"]["orphanic_detection"]["fix_flow"]
    check(
        'f"domain_{domain}": f"{domain} ({count})"' in navigation_text
        and 'from ..entity_navigation import EntitySelectionFlow, PrefixLevel' in orphanic_text
        and 'mode=selector.SelectSelectorMode.LIST' in orphanic_text
        and 'vol.Optional("entity_ids", default=self._selected_ids)' in orphanic_text
        and 'if action == "back":' in navigation_text
        and orphanic_text.count("await manager.async_ignore(") == 1
        and "await manager.async_ignore(" in orphanic_text.split("def async_step_ignore_selected(", 1)[1]
        and "async_step_review_ignore" not in orphanic_text
        and 'visible={"field": "action", "value": "delete"}' in orphanic_text
        and "selector.ConstantSelector(" in orphanic_text
        and "All historical data for the selected entities will be permanently deleted." in orphanic_text
        and 'return self.async_abort(reason="delete_unavailable")' in orphanic_text,
        "Orphanic uses native recursive menus, direct Submit and conditional Delete warning",
    )
    check(
        set(orphanic_flow["step"]) == {"init", "select_group", "ignore_selected"}
        and set(orphanic_flow["step"]["ignore_selected"]["data"]) ==
            {"entity_ids", "action", "delete_warning"}
        and "scope" in orphanic_flow["step"]["select_group"]["description"]
        and "scope" in orphanic_flow["step"]["ignore_selected"]["description"],
        "Orphanic recursive Repairs translations match UI actions",
    )

    config_flow_text = (COMPONENT / "config_flow.py").read_text(encoding="utf-8")
    options_flow = load_json(strings_path)["options"]
    check(
        "current_ids = _current_entity_ids(self.hass)" in orphanic_text
        and "set(registry.entities) | set(hass.states.async_entity_ids())" in orphanic_text,
        "Orphanic scans both Registry and live State Machine",
    )
    check(
        "from .entity_navigation import EntitySelectionFlow, PrefixLevel" in config_flow_text
        and config_flow_text.count("await manager.async_unignore(") == 1
        and "await manager.async_unignore(" in config_flow_text.split("def async_step_ignored_select_entities(", 1)[1]
        and "async_step_review_remove" not in config_flow_text
        and {"orphanic_ignored", "ignored_select_group", "ignored_select_entities"}
            <= set(options_flow["step"])
        and "review_remove" not in options_flow["step"]
        and "delete_unavailable" in orphanic_flow["abort"]
        and "async_step_delete_unavailable" not in orphanic_text
        and "async_step_back_to_selection" not in orphanic_text
        and "async_step_back_to_domains" not in orphanic_text,
        "Ignored entities navigation and informational Delete translations match",
    )

    check(
        'async def async_step_select_all(' in navigation_text
        and 'options["select_all"] = f"Select All ({level.count})"' in navigation_text
        and all("options=entity_options(level.individuals, record_counts)" in source
                and "return await self._submit_selection(user_input)" in source
                and "self._prepare_leaf(level)" in source
                for source in (orphanic_repairs_text, config_flow_text)),
        "Both Orphanic flows support flat Select All and cached record-count labels",
    )

    sensor_text = (COMPONENT / "sensor.py").read_text(encoding="utf-8")
    worker_text = (COMPONENT / "worker.py").read_text(encoding="utf-8")
    strings = load_json(strings_path)
    button_text = (COMPONENT / "button.py").read_text(encoding="utf-8")
    check(
        all(f'"{name}"' in sensor_text for name in (
            "Queued migrations", "Completed migrations", "Skipped migrations",
            "Failed migrations", "Orphaned entities", "Ignored entities",
        ))
        and '"name": "Migrator"' in sensor_text
        and sensor_text.count("orphanic_device_info(entry)") == 3
        and '(DOMAIN, entry.entry_id)' in sensor_text
        and button_text.count("orphanic_device_info(entry)") == 2
        and "orphanic_device_info(entry)" in (COMPONENT / "binary_sensor.py").read_text()
        and '(DOMAIN, f"{entry.entry_id}_orphanic")' in (COMPONENT / "helpers.py").read_text()
        and 'f"{entry.entry_id}_{key}"' in sensor_text
        and 'f"{entry.entry_id}_orphanic_{key}"' in sensor_text
        and 'f"{entry.entry_id}_orphanic_scan"' in button_text,
        "Separate Migrator and Orphanic devices retain entity unique ID templates",
    )
    sections = options_flow["step"]["settings"]["sections"]
    check(
        list(options_flow["step"]["init"]["menu_options"]) == ["settings", "orphanic_ignored"]
        and list(sections) == ["general", "migrator"]
        and "trace_log_enabled" in sections["general"]["data"]
        and "migration_delay_seconds" in sections["migrator"]["data"]
        and "manage_ignore_list" not in config_flow_text
        and "describe_connection(self.hass, self.config_entry)" in config_flow_text
        and "selector.TextSelector(" in config_flow_text
        and "multiline=True, read_only=True" in config_flow_text
        and 'f"Database type: {backend_name}"' in config_flow_text
        and "connection_introduction" in config_flow_text
        and 'connection_info_' not in config_flow_text
        and strings["options"]["step"]["settings"]["sections"]["general"]["description"] == "{connection_introduction}"
        and "**self.config_entry.options" in config_flow_text
        and all(strings["issues"][key]["title"].startswith("Migrator: ")
                for key in ("history_conflict", "entity_deleted")),
        "Native Settings menu separates editing and Ignore List; backend supplies read-only details",
    )
    check(
        '"value": "clear", "label": "Clear selected until next scan"' in orphanic_text
        and 'vol.Required("action", default="clear")' in orphanic_text
        and 'await manager.async_clear_records(self._selected_ids)' in orphanic_text
        and "orphanic_records_cleared" in orphanic_flow["abort"],
        "Clear selected is first and default, respecting validated selection",
    )
    gate_text = (COMPONENT / "migrator" / "status.py").read_text(encoding="utf-8")
    binary_text = (COMPONENT / "binary_sensor.py").read_text(encoding="utf-8")
    check(
        "Platform.BINARY_SENSOR" in const_text
        and '"Blocked by Migrator"' in binary_text
        and '"reason": reason' in binary_text
        and "self._manager.blocked_reason" in binary_text
        and orphanic_text.count("if reason := self.blocked_reason:") == 3
        and "eventor.deletion_request(" in gate_text
        and gate_text.count("eventor.status_counts()") == 2
        and "eventor.journal_entries()" not in gate_text
        and "registry.async_remove(entity_id)" in sensor_text,
        "Diagnostic binary sensor and Orphanic scan use the same read-only gate; retired sensors removed",
    )
    check(
        'module: str = "Migrator"' in trace_text
        and 'module="EHM"' in migrator_text
        and '[{module}] {message}' in trace_text
        and 'self._trace.async_write(message, module="Orphanic")' in orphanic_text
        and 'await self._async_trace("SCAN START")' in orphanic_text
        and "SCAN COMPLETE" in orphanic_text and "SCAN FAILED" in orphanic_text,
        "One shared trace instance supports Migrator, Orphanic and EHM prefixes",
    )

    check(
        'return "blocked"' in orphanic_text
        and orphanic_text.count("self._last_request_blocked = True") == 3
        and '"label": "Add to Ignore List"' in orphanic_text
        and 'delete_label = "Delete history of selected entities from DB"' in orphanic_text,
        "Blocked scan requests and concise Orphanic action labels",
    )
    for source in (sensor_text, binary_text, button_text):
        check('frozenset({"description"})' in source and '"description"' in source,
              "Entity descriptions are excluded from Recorder")
    check('"reason": reason' in binary_text, "Blocked sensor retains dynamic reason")

    check(
        '"Clear Scan"' in button_text
        and 'f"{entry.entry_id}_orphanic_clear_scan"' in button_text
        and "await self._manager.async_clear_scan()" in button_text
        and 'await manager.async_clear_scan(source="Migrator")' in integration_text
        and "self._scan_generation += 1" in orphanic_text
        and "self._async_scan(self._scan_generation)" in orphanic_text
        and "async with self._state_lock:" in orphanic_text
        and "generation != self._scan_generation" in orphanic_text
        and "_registry_change_affects_orphanic(event.data)" in integration_text,
        "Manual and automatic Clear Scan share generation-safe cache invalidation",
    )

    check(
        '"records": self._records' not in orphanic_text
        and '"last_scan": self._last_scan' not in orphanic_text
        and 'self._clear_dirty' not in orphanic_text
        and 'self._manager.active_count if self._manager.last_scan is not None else None' in sensor_text,
        "Session-only scan results, persistent Ignore List and unknown count before scan",
    )

    check(
        not (COMPONENT / "engine").exists()
        and not (COMPONENT / "orphanic.py").exists()
        and not (COMPONENT / "migrator_status.py").exists()
        and all((COMPONENT / "migrator" / name).is_file()
                for name in ("__init__.py", "manager.py", "eventor.py", "timeline.py", "journal.py", "ledger.py", "ownership.py", "monitoring.py", "status.py", "repairs.py"))
        and all((COMPONENT / "orphanic" / name).is_file()
                for name in ("__init__.py", "manager.py", "repairs.py")),
        "Module layout separates Migrator and Orphanic without legacy files",
    )
    check(
        "async def async_create_fix_flow(" in dispatch_text
        and "class " not in dispatch_text
        and "class TraceLog:" in trace_text and "class TraceLog:" not in worker_text
        and "def unit_classes(" in helpers_text
        and "UNIT_CONVERTERS.values()" in helpers_text
        and "unit_conversion" not in worker_text and "unit_conversion" not in repairs_text
        and "def _history_cache(" in repairs_text
        and repairs_text.count("def _history_cache(") == 1
        and "eventor.current_conflicts()" in repairs_text
        and 'async_entries("influxdb", include_disabled=False)' in flux_text
        and "from homeassistant.core import HomeAssistant, split_entity_id" in flux_text
        and "def split_entity_id(" not in helpers_text,
        "Native HA utilities, shared helpers, trace and Repairs dispatch",
    )

    check(
        "async_close_restored_deletion" in repairs_text
        and "eventor.restoration_for_deletion(event)" in repairs_text
        and "allow_new=lambda:" in repairs_text
        and "restored_closed = await self._async_resolve_restoration(deletion_event)" in migrator_text
        and "await self._async_resolve_restoration(lifecycle[-2])" in migrator_text
        and "not await self._async_resolve_restoration(timeline_event)" in migrator_text
        and "ENTITY RESTORATION" in migrator_text
        and "await eventor.async_record_creation(" in integration_text
        and "await migrator.async_on_" not in integration_text
        and "await self._async_process_request(job)" in migrator_text,
        "Restoration reconciles old, live and late deletion issues; stale approvals guarded",
    )
    for key, title in (
        ("history_conflict", "Migrator — Resolve history conflict"),
        ("entity_deleted", "Migrator — Resolve deleted entity history"),
        ("orphanic_detection", "Orphanic — Resolve orphaned entity history"),
    ):
        check(strings["issues"][key]["fix_flow"]["step"]["init"]["title"] == title,
              f"Consistent Repair dialog title: {key}")

    check(
        "class MigratorManager:" in migrator_text
        and "async def _async_processing_loop(" in migrator_text
        and "async def async_worker(" in worker_text
        and "async def _async_worker(" in worker_text
        and "async_worker(hass, entry, eventor, backend, trace)" in integration_text
        and "await async_execute_claimed_write(" not in migrator_text
        and "eventor.async_claim_next(" not in worker_text
        and "eventor.has_write_work(" in migrator_text
        and "def _classify(" in migrator_text
        and "def _classify(" not in worker_text
        and "async def async_execute_claimed_write(" in worker_text
        and "async def async_execute_deletion(" in worker_text
        and "migrator.async_run()" in integration_text,
        "Independent Manager analysis and Worker execution loops share durable Journal admission",
    )

    # Production code must cross the public Eventor boundary.
    private_modules = {"timeline", "journal", "eventor_storage"}
    for path in COMPONENT.rglob("*.py"):
        if path.parent == COMPONENT / "migrator" and path.stem in private_modules | {"eventor"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = {alias.name.split(".")[-1] for alias in node.names}
                if isinstance(node, ast.ImportFrom):
                    names.add((node.module or "").split(".")[-1])
                if names & private_modules:
                    raise AssertionError(f"Private Eventor import: {path}:{node.lineno}")
            if isinstance(node, ast.Attribute) and node.attr in {
                "_timeline", "_journal", "timeline_entries", "journal_entries"
            }:
                raise AssertionError(f"Private or unfiltered access: {path}:{node.lineno}")
    check(True, "Production modules use the public Eventor interface")

    eventor_text = (COMPONENT / "migrator" / "eventor.py").read_text(encoding="utf-8")
    check(
        "await self._journal.async_register_event(event)" in eventor_text
        and "await eventor.async_reconcile()" in integration_text
        and all(f"await eventor.async_record_{kind}(" in integration_text
                for kind in ("creation", "rename", "delete", "restore", "baselines"))
        and all("async_register_event(" not in path.read_text(encoding="utf-8")
                for path in COMPONENT.rglob("*.py") if path.name not in {"journal.py", "eventor.py"}),
        "Eventor coordinates registration and startup recovery",
    )

    navigation_tests = runpy.run_path(str(ROOT / "scripts" / "test_entity_navigation.py"))
    navigation_tests["run_tests"](COMPONENT)
    check(True, "Recursive navigation and isolated Repairs flow tests passed")

    restoration_tests = runpy.run_path(str(ROOT / "scripts" / "test_restoration.py"))
    restoration_tests["run_tests"](COMPONENT)
    check(True, "Restoration lifecycle, approval race, stale dialog and history scope tests passed")

    history_tests = runpy.run_path(str(ROOT / "scripts" / "test_history_synchronization.py"))
    history_tests["run_tests"](COMPONENT)
    check(True, "History synchronization and cancellation tests passed")

    segment_tests = runpy.run_path(str(ROOT / "scripts" / "test_segment_model.py"))
    segment_tests["run_tests"](COMPONENT)
    check(True, "Isolated segment revision model passed")

    workflow_tests = runpy.run_path(str(ROOT / "scripts" / "test_segment_workflows.py"))
    workflow_tests["run_tests"](COMPONENT)
    check(True, "Isolated whole-segment Worker and deletion recovery passed")

    timeline_tests = runpy.run_path(str(ROOT / "scripts" / "test_timeline.py"))
    timeline_tests["run_tests"](COMPONENT)
    check(True, "Lifecycle, Timeline and Monitoring diagnostics passed")

    check(not (COMPONENT / "ledger_archive_action.py").exists()
          and not (COMPONENT / "backends" / "ledger_archive.py").exists(),
          "Temporary Ledger archive code removed")
    check('timeline-processing-v5' in const_text
          and "backend.initialize_ledger" in integration_text
          and "has_processing_state()" in integration_text
          and "_ehm_ledger_" in flux_text
          and "async_get_instance_id(hass)" in integration_text,
          "Instance Ledger initialization precedes lifecycle work and Journal uses current schema")

    python_files = sorted(COMPONENT.rglob("*.py")) + [Path(__file__)]
    for path in python_files:
        source = path.read_text(encoding="utf-8")
        compile(source, str(path), "exec")
    check(True, f"Python syntax compiles ({len(python_files)} files)")

    print(f"\nStatic validation passed for Entity History Migrator {version}.")
    print("This does not replace Home Assistant runtime or InfluxDB write testing.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as err:  # noqa: BLE001
        print(f"FAIL  {err}", file=sys.stderr)
        raise SystemExit(1) from err
