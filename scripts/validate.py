#!/usr/bin/env python3
"""Run lightweight static checks for the repository."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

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
    const_text = (COMPONENT / "const.py").read_text(encoding="utf-8")
    match = re.search(r"^VERSION\s*=\s*['\"]([^'\"]+)['\"]", const_text, re.MULTILINE)
    check(match is not None, "const.py declares VERSION")
    check(match.group(1) == version, "manifest.json and const.py versions match")

    repairs_text = (COMPONENT / "repairs.py").read_text(encoding="utf-8")
    check(
        'def _format_repairs_timestamp(' in repairs_text
        and 'dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z")' in repairs_text,
        "Repairs timestamp formatter uses HA local timezone and consistent display format",
    )
    check(
        '"start": _format_repairs_timestamp(str(summary["start"]))' in repairs_text
        and '"stop": _format_repairs_timestamp(str(summary["stop"]))' in repairs_text,
        "deletion range start/stop use the shared Repairs timestamp formatter",
    )
    check(
        "_format_repairs_timestamp(first)" in repairs_text
        and "_format_repairs_timestamp(last)" in repairs_text,
        "first/last-seen values use the shared Repairs timestamp formatter",
    )

    orphanic_text = (COMPONENT / "orphanic.py").read_text(encoding="utf-8")
    base_text = (COMPONENT / "backends" / "base.py").read_text(encoding="utf-8")
    flux_text = (COMPONENT / "backends" / "influxdb_flux.py").read_text(encoding="utf-8")
    integration_text = (COMPONENT / "__init__.py").read_text(encoding="utf-8")
    check(
        "def list_physical_history(" in base_text
        and "def list_physical_history(" in flux_text
        and "self._backend.list_physical_history" in orphanic_text
        and "OrphanicManager(hass, entry, backend)" in integration_text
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
        'f"domain_{domain}": f"{domain} ({count})"' in orphanic_text
        and 'def __getattr__(self, name: str)' in orphanic_text
        and 'menu_options=options' in orphanic_text
        and 'key=lambda pair: (-pair[1], pair[0])' in orphanic_text
        and 'rows = _selection_rows(available)' in orphanic_text
        and 'mode=selector.SelectSelectorMode.LIST' in orphanic_text
        and 'vol.Required("action", default="ignore")' in orphanic_text
        and 'action != "ignore"' in orphanic_text
        and "def async_step_confirm_ignore(" in orphanic_text
        and "def async_step_back_to_selection(" in orphanic_text
        and orphanic_text.count("await manager.async_ignore(") == 1
        and "await manager.async_ignore(" in orphanic_text.split("def async_step_confirm_ignore(", 1)[1],
        "Orphanic groups domains and prefix rows; only Confirm saves the selection",
    )
    check(
        set(orphanic_flow["step"]) == {"init", "ignore_selected", "review_ignore"}
        and set(orphanic_flow["step"]["ignore_selected"]["data"]) == {"entity_ids", "action"}
        and set(orphanic_flow["step"]["review_ignore"]["menu_options"]) ==
        {"confirm_ignore", "back_to_selection", "back_to_domains"}
        and "domain_count" in orphanic_flow["step"]["init"]["description"],
        "Orphanic grouped Repairs translations match UI actions",
    )

    # Execute the pure grouping function without importing Home Assistant.
    import ast

    tree = ast.parse(orphanic_text)
    grouping = next(node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == "_selection_rows")
    scope: dict[str, Any] = {}
    exec(compile(ast.Module(body=[grouping], type_ignores=[]), "<grouping>", "exec"), scope)
    make_rows = scope["_selection_rows"]
    sample = ["sensor.aaa_led_test_wifi_rssi", "sensor.aaa_led_test_last_boot",
              "sensor.byt3_power", "sensor.byt3_energy", "sensor.single", "sensor.byt30_power"]
    expected = {
        "group:sensor.aaa_led_test_": sorted(sample[:2]),
        "group:sensor.byt3_": sorted(sample[2:4]),
        "sensor.byt30_power": ["sensor.byt30_power"],
        "sensor.single": ["sensor.single"],
    }
    rows = make_rows(sample)
    check(rows == expected and list(rows) == list(expected)
          and make_rows(list(reversed(sample))) == expected,
          "Orphanic groups two or more by complete prefixes, groups first, stable ordering")
    check(
        make_rows([]) == {}
        and make_rows(["sensor.foo_bar"]) == {"sensor.foo_bar": ["sensor.foo_bar"]}
        and make_rows(["sensor.foo_bar", "sensor.foo_bar_baz"]) ==
        {"group:sensor.foo_": ["sensor.foo_bar", "sensor.foo_bar_baz"]}
        and make_rows(["sensor.foo_a", "switch.foo_a"]) ==
        {"sensor.foo_a": ["sensor.foo_a"], "switch.foo_a": ["switch.foo_a"]},
        "Orphanic grouping handles empty, singleton, prefix boundary and mixed-domain cases",
    )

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
