"""Exercise prefix navigation and Repairs flow without a Home Assistant install."""

from __future__ import annotations

import ast
import asyncio
from collections import Counter
import logging
from pathlib import Path
import re
import runpy
from types import SimpleNamespace
from typing import Any


def run_tests(component: Path) -> None:
    nav = runpy.run_path(str(component / "entity_navigation.py"))
    Navigator = nav["EntityPrefixNavigator"]
    ids = [
        "sensor.esp_001_temperature", "sensor.esp_001_humidity",
        "sensor.esp_002_temperature", "sensor.esp_002_humidity",
        "sensor.esp_status", "sensor.aaa_led_test_power",
        "sensor.aaa_led_test_energy", "sensor.single",
        "sensor.esp2_temperature", "switch.esp_001_temperature",
    ]
    navigator = Navigator("sensor")
    level = navigator.level(ids)
    assert list(level.groups) == ["sensor.aaa_led_test_", "sensor.esp_"]
    assert level.individuals == ("sensor.esp2_temperature", "sensor.single")
    navigator.open_group(level, "sensor.esp_")
    esp = navigator.level(ids)
    assert list(esp.groups) == ["sensor.esp_001_", "sensor.esp_002_"]
    assert esp.individuals == ("sensor.esp_status",)
    navigator.open_group(esp, "sensor.esp_001_")
    leaf = navigator.level(ids)
    assert not leaf.groups and len(leaf.individuals) == 2
    assert navigator.back() and navigator.level(ids) == esp
    navigator.open_individuals(esp)
    assert navigator.level(ids).individuals == ("sensor.esp_status",)
    assert navigator.back() and navigator.level(ids) == esp
    assert navigator.back() and navigator.level(ids) == level
    assert not navigator.back()
    assert Navigator("sensor").level([]).count == 0
    assert Navigator("sensor").level(["sensor.single"]).individuals == ("sensor.single",)
    unrelated = ["sensor.foo_a", "sensor.bar_a"]
    assert not Navigator("sensor").level(unrelated).groups
    all_grouped = ["sensor.foo_a", "sensor.foo_b", "sensor.bar_a", "sensor.bar_b"]
    assert not Navigator("sensor").level(all_grouped).individuals
    compressed = Navigator("sensor").level(["sensor.a_b_c_x", "sensor.a_b_c_y"])
    assert compressed.prefix == "sensor.a_b_c_" and not compressed.groups
    boundary = Navigator("sensor").level(["sensor.foo_bar", "sensor.foo_bar_baz"])
    assert boundary.individuals == ("sensor.foo_bar", "sensor.foo_bar_baz")

    def collect(navigator, values):
        current = navigator.level(values)
        if not current.groups:
            return list(current.individuals)
        result = []
        for prefix in current.groups:
            navigator.open_group(current, prefix)
            result.extend(collect(navigator, values))
            assert navigator.back()
        if current.individuals:
            navigator.open_individuals(current)
            result.extend(collect(navigator, values))
            assert navigator.back()
        return result

    for values in (ids, all_grouped, unrelated, ids * 2, [], list(reversed(ids))):
        result = collect(Navigator("sensor"), values)
        assert sorted(result) == sorted({item for item in values if item.startswith("sensor.")})

    # Load the actual flow class with lightweight stubs, not a simulated copy
    # of its navigation logic. This does not emulate HA's frontend or schemas.
    class Flow:
        def async_show_menu(self, **kwargs):
            return {"type": "menu", **kwargs}
        def async_show_form(self, **kwargs):
            return {"type": "form", **kwargs}
        def async_abort(self, **kwargs):
            return {"type": "abort", **kwargs}

    class Manager:
        def __init__(self, values):
            self.ids = list(values)
            self.saved = []
        @property
        def active_records(self):
            return [{"entity_id": item} for item in sorted(set(self.ids))]
        @property
        def active_count(self):
            return len(self.ids)
        last_scan = None
        async def async_ignore(self, selected):
            if not set(selected).issubset(self.ids):
                return False
            self.saved.extend(selected)
            return True

    def field(key, default=None):
        return key, tuple(default) if isinstance(default, list) else default

    schema = SimpleNamespace(Schema=lambda value: value, Optional=field, Required=field)
    selectors = SimpleNamespace(
        SelectSelector=lambda config: config,
        SelectSelectorConfig=lambda **kw: kw,
        SelectSelectorMode=SimpleNamespace(LIST="list", DROPDOWN="dropdown"),
    )
    tree = ast.parse((component / "orphanic.py").read_text(encoding="utf-8"))
    flow_node = next(node for node in tree.body
                     if isinstance(node, ast.ClassDef) and node.name == "OrphanicRepairFlow")
    module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], flow_node],
                        type_ignores=[])
    scope = {**nav, "RepairsFlow": Flow, "OrphanicManager": Manager, "Any": Any,
             "Counter": Counter, "re": re, "vol": schema, "selector": selectors,
             "DOMAIN": "entity_history_migrator", "_format_time": lambda _: "—",
             "_LOGGER": logging.getLogger(__name__)}
    exec(compile(module, "<orphanic flow>", "exec"), scope)
    RepairFlow = scope["OrphanicRepairFlow"]

    async def exercise():
        manager = Manager(ids)
        flow = RepairFlow()
        flow.data = {"entry_id": "test"}
        flow.hass = SimpleNamespace(data={"entity_history_migrator": {"test": {"orphanic": manager}}})
        assert (await flow.async_step_init())["step_id"] == "init"
        menu = await flow.async_step_domain_sensor()
        assert menu["menu_options"]["individual_entities"] == "Individual entities (2)"
        esp_key = next(key for key, label in menu["menu_options"].items()
                       if label == "sensor.esp_ (5)")
        child = await getattr(flow, "async_step_" + esp_key)()
        assert child["menu_options"]["individual_entities"] == "Individual entities (1)"
        first_key = next(key for key, label in child["menu_options"].items()
                         if label == "sensor.esp_001_ (2)")
        form = await getattr(flow, "async_step_" + first_key)()
        assert form["type"] == "form"
        assert form["data_schema"][("entity_ids", ())]["options"] == [
            "sensor.esp_001_humidity", "sensor.esp_001_temperature"]
        assert (await flow.async_step_ignore_selected({"action": "back"}))["menu_options"] == child["menu_options"]
        form = await getattr(flow, "async_step_" + first_key)()
        chosen = ["sensor.esp_001_humidity"]
        review = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen})
        assert review["step_id"] == "review_ignore" and not manager.saved
        form = await flow.async_step_back_to_selection()
        assert ("entity_ids", tuple(chosen)) in form["data_schema"]
        review = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen})
        assert (await flow.async_step_confirm_ignore())["reason"] == "orphanic_ignore_saved"
        assert manager.saved == chosen

        # Explicit selection cannot cross a leaf or be silently expanded.
        menu = await flow.async_step_domain_sensor()
        await getattr(flow, "async_step_" + esp_key)()
        await getattr(flow, "async_step_" + first_key)()
        result = await flow.async_step_ignore_selected(
            {"action": "ignore", "entity_ids": ["sensor.single"]})
        assert result["reason"] == "stale_selection"
        assert manager.saved == chosen

        # A stale group menu must not silently navigate into a changed group.
        menu = await flow.async_step_domain_sensor()
        manager.ids.append("sensor.esp_001_voltage")
        result = await getattr(flow, "async_step_" + esp_key)()
        assert result["reason"] == "stale_selection"
        manager.ids.remove("sensor.esp_001_voltage")

        # A selected entity disappearing before Confirm must not be saved.
        await flow.async_step_domain_sensor()
        await getattr(flow, "async_step_" + esp_key)()
        await getattr(flow, "async_step_" + first_key)()
        await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen})
        manager.ids.remove(chosen[0])
        assert (await flow.async_step_confirm_ignore())["reason"] == "stale_selection"
        assert manager.saved == chosen

        # Domain with no prefix groups goes directly to a form; Back has no
        # requirement for a checked entity.
        manager.ids = ["sensor.first", "sensor.second"]
        form = await flow.async_step_domain_sensor()
        assert form["type"] == "form"
        invalid = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": []})
        assert invalid["errors"] == {"entity_ids": "invalid_selection"}
        assert (await flow.async_step_ignore_selected({"action": "back"}))["step_id"] == "init"

    asyncio.run(exercise())


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
    print("Recursive navigation and isolated Repairs flow tests passed")
