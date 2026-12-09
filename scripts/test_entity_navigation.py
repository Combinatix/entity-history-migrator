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
    SelectionFlow = nav["EntitySelectionFlow"]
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
    navigator.open_all(level)
    flat = navigator.level(ids)
    assert flat.all_only and not flat.groups
    assert flat.individuals == tuple(sorted(item for item in ids if item.startswith("sensor.")))
    assert navigator.back() and navigator.level(ids) == level
    navigator.open_group(level, "sensor.esp_")
    navigator.open_all(esp)
    assert navigator.level(ids).individuals == tuple(sorted(item for item in ids if item.startswith("sensor.esp_")))
    assert navigator.back() and navigator.level(ids) == esp
    assert navigator.back() and navigator.level(ids) == level
    all_domains = Navigator(None)
    assert all_domains.level(ids).individuals == tuple(sorted(set(ids)))
    assert all_domains.level(ids).label == "*"
    assert level.label == "sensor.*" and flat.label == "sensor.*"
    assert esp.label == "sensor.esp_*" and leaf.label == "sensor.esp_001_*"
    assert not all_domains.back()
    assert nav["entity_options"](["sensor.a", "sensor.b", "sensor.c"],
                                {"sensor.a": 125430, "sensor.b": 0}) == [
        {"value": "sensor.a", "label": "sensor.a (125 430)"},
        {"value": "sensor.b", "label": "sensor.b (0)"},
        {"value": "sensor.c", "label": "sensor.c (unknown)"},
    ]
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
        def async_create_entry(self, **kwargs):
            return {"type": "create_entry", **kwargs}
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
        def record_counts(self):
            return {item: 125430 for item in self.ids if item != "sensor.single"}
        @property
        def active_count(self):
            return len(self.ids)
        last_scan = None
        @property
        def ignored_ids(self):
            return sorted(set(self.ids))
        async def async_unignore(self, selected):
            if not set(selected).issubset(self.ids):
                return False
            self.saved.extend(selected)
            self.ids = [item for item in self.ids if item not in selected]
            self.scan_requested = True
            return True
        scan_status = "complete"
        blocked_reason = None
        async def async_clear_records(self, selected):
            self.ids = [item for item in self.ids if item not in selected]
            return True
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
        ConstantSelector=lambda config: config,
        ConstantSelectorConfig=lambda **kw: kw,
        TextSelector=lambda config: config,
        TextSelectorConfig=lambda **kw: kw,
    )
    tree = ast.parse((component / "orphanic" / "manager.py").read_text(encoding="utf-8"))
    flow_tree = ast.parse((component / "orphanic" / "repairs.py").read_text(encoding="utf-8"))
    flow_node = next(node for node in flow_tree.body
                     if isinstance(node, ast.ClassDef) and node.name == "OrphanicRepairFlow")
    module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], flow_node],
                        type_ignores=[])
    scope = {**nav, "RepairsFlow": Flow, "OrphanicManager": Manager, "Any": Any,
             "Counter": Counter, "re": re, "vol": schema, "selector": selectors,
             "DOMAIN": "entity_history_migrator", "format_timestamp": lambda _: "—",
             "_LOGGER": logging.getLogger(__name__),
             "data_entry_flow": SimpleNamespace(Optional=lambda key, default, visible:
                 (key, default, visible["field"], visible["value"]))}
    exec(compile(module, "<orphanic flow>", "exec"), scope)
    RepairFlow = scope["OrphanicRepairFlow"]
    assert issubclass(RepairFlow, SelectionFlow)

    async def exercise():
        manager = Manager(ids)
        flow = RepairFlow()
        flow.data = {"entry_id": "test"}
        flow.hass = SimpleNamespace(data={"entity_history_migrator": {"test": {"orphanic": manager}}})
        root = await flow.async_step_init()
        assert root["menu_options"]["select_all"] == "Select All (10)"
        assert list(root["menu_options"])[-2:] == ["select_all", "recheck"]
        form = await flow.async_step_select_all()
        all_ids = tuple(sorted(ids))
        assert ("entity_ids", all_ids) in form["data_schema"]
        assert {"value": "sensor.single", "label": "sensor.single (unknown)"} in form["data_schema"][("entity_ids", all_ids)]["options"]
        assert (await flow.async_step_ignore_selected({"action": "back"}))["menu_options"] == root["menu_options"]
        manager.ids.append("sensor.new")
        assert (await flow.async_step_select_all())["reason"] == "stale_selection"
        manager.ids.remove("sensor.new")
        menu = await flow.async_step_domain_sensor()
        assert list(menu["menu_options"])[-2:] == ["select_all", "back_level"]
        assert menu["menu_options"]["select_all"] == "Select All (9)"
        form = await flow.async_step_select_all()
        domain_ids = tuple(sorted(item for item in ids if item.startswith("sensor.")))
        assert ("entity_ids", domain_ids) in form["data_schema"]
        assert (await flow.async_step_ignore_selected({"action": "back"}))["menu_options"] == menu["menu_options"]
        assert menu["menu_options"]["individual_entities"] == "Individual entities (2)"
        esp_key = next(key for key, label in menu["menu_options"].items()
                       if label == "sensor.esp_ (5)")
        child = await getattr(flow, "async_step_" + esp_key)()
        assert child["menu_options"]["individual_entities"] == "Individual entities (1)"
        assert child["menu_options"]["select_all"] == "Select All (5)"
        form = await flow.async_step_select_all()
        assert ("entity_ids", tuple(sorted(item for item in ids if item.startswith("sensor.esp_")))) in form["data_schema"]
        assert (await flow.async_step_ignore_selected({"action": "back"}))["menu_options"] == child["menu_options"]
        first_key = next(key for key, label in child["menu_options"].items()
                         if label == "sensor.esp_001_ (2)")
        form = await getattr(flow, "async_step_" + first_key)()
        assert form["type"] == "form"
        all_leaf = ("sensor.esp_001_humidity", "sensor.esp_001_temperature")
        assert form["data_schema"][("entity_ids", all_leaf)]["options"] == [
            {"value": item, "label": f"{item} (125 430)"} for item in all_leaf
        ]
        assert form["data_schema"][("delete_warning", True, "action", "delete")] == {
            "value": True,
            "label": "⚠️ All historical data for the selected entities will be permanently deleted.",
        }
        assert (await flow.async_step_ignore_selected({"action": "back"}))["menu_options"] == child["menu_options"]
        form = await getattr(flow, "async_step_" + first_key)()
        chosen = ["sensor.esp_001_humidity"]
        notice = await flow.async_step_ignore_selected({"action": "delete", "entity_ids": chosen})
        assert notice["type"] == "abort" and notice["reason"] == "delete_unavailable"
        assert not manager.saved and "menu_options" not in notice
        # Reopen the Repair after the terminal informational dialog.
        await flow.async_step_domain_sensor()
        await getattr(flow, "async_step_" + esp_key)()
        await getattr(flow, "async_step_" + first_key)()
        result = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen})
        assert result["type"] == "abort" and result["reason"] == "orphanic_ignore_saved"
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

        # A selected entity disappearing before Submit must not be saved.
        await flow.async_step_domain_sensor()
        await getattr(flow, "async_step_" + esp_key)()
        await getattr(flow, "async_step_" + first_key)()
        manager.ids.remove(chosen[0])
        assert (await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen}))["reason"] == "stale_selection"
        assert manager.saved == chosen

        # Domain with no prefix groups goes directly to a form; Back has no
        # requirement for a checked entity.
        manager.ids = ["sensor.first", "sensor.second"]
        form = await flow.async_step_domain_sensor()
        assert form["type"] == "form"
        invalid = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": []})
        assert invalid["errors"] == {"entity_ids": "invalid_selection"}
        assert (await flow.async_step_ignore_selected({"action": "back"}))["step_id"] == "init"

        # Older HA marker rejects visible; warning stays in the dropdown.
        original = scope["data_entry_flow"]
        scope["data_entry_flow"] = SimpleNamespace(Optional=field)
        try:
            form = await flow.async_step_domain_sensor()
            options = form["data_schema"][("action", "clear")]["options"]
            assert {"value": "delete", "label": "⚠ Delete history of selected entities from DB"} in options
            assert not any(key[0] == "delete_warning" for key in form["data_schema"])
        finally:
            scope["data_entry_flow"] = original

        # Cross-domain selection applies only submitted IDs, never the whole scope.
        manager.ids = list(ids)
        manager.saved = []
        await flow.async_step_init()
        await flow.async_step_select_all()
        chosen = ["sensor.single", "switch.esp_001_temperature"]
        result = await flow.async_step_ignore_selected({"action": "ignore", "entity_ids": chosen})
        assert result["reason"] == "orphanic_ignore_saved" and manager.saved == chosen

        # Clear defaults to the first option and respects the selection.
        await flow.async_step_init()
        form = await flow.async_step_select_all()
        options = form["data_schema"][("action", "clear")]["options"]
        assert [item["value"] for item in options] == ["clear", "ignore", "delete", "back"]
        invalid = await flow.async_step_ignore_selected({"action": "clear", "entity_ids": []})
        assert invalid["errors"] == {"entity_ids": "invalid_selection"}
        result = await flow.async_step_ignore_selected({"action": "clear", "entity_ids": ["sensor.single"]})
        assert result["reason"] == "orphanic_records_cleared"
        assert set(manager.ids) == set(ids) - {"sensor.single"} and manager.saved == chosen

    asyncio.run(exercise())

    # Exercise scan status transitions using the actual manager methods.
    manager_ast = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                       and node.name == "OrphanicManager")
    scan_nodes = [node for node in manager_ast.body
                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and node.name in {"blocked_reason", "scan_status", "request_scan", "_async_scan", "async_clear_scan"}]
    test_class = ast.ClassDef(name="ScanManager", bases=[], keywords=[],
                              body=scan_nodes, decorator_list=[])
    scan_scope = {"_LOGGER": logging.getLogger(__name__), "datetime": __import__("datetime").datetime,
                  "UTC": __import__("datetime").UTC, "_current_entity_ids": lambda _: set()}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[test_class], type_ignores=[])),
                 "<scan status>", "exec"), scan_scope)

    async def exercise_scan_status():
        manager = scan_scope["ScanManager"]()
        manager._state_lock = asyncio.Lock()
        manager._scan_generation = 0
        manager._clear_pending = 0
        manager._scan_task = None
        manager._last_scan = None
        manager._last_error = None
        manager._last_request_blocked = False
        gate = [None]
        manager._scan_gate = lambda: gate[0]
        events = []
        async def trace(message):
            events.append(message)
        async def save():
            raise AssertionError("Scan and Clear Scan must not write the Ignore List store")
        manager._async_trace = trace
        manager._async_save = save
        manager.sync_issue = lambda: None
        manager._ignored = set()
        manager.ignored_count = 0
        manager._records = {}
        manager._backend = SimpleNamespace(list_physical_history=lambda: {})
        async def query(fn):
            return fn()
        manager.hass = SimpleNamespace(async_add_executor_job=query)
        manager.entry = SimpleNamespace(async_create_background_task=lambda hass, coro, name: asyncio.create_task(coro))
        assert manager.scan_status == "not_scanned"
        gate[0] = "Open Migrator issues: 1"
        assert not manager.request_scan()
        assert manager.scan_status == "blocked" and manager._last_scan is None
        gate[0] = None
        assert manager.scan_status == "blocked"
        assert manager.request_scan()
        assert manager.scan_status == "scanning"
        assert not manager.request_scan()
        await manager._scan_task
        assert manager.scan_status == "complete" and manager._last_scan is not None
        previous = manager._last_scan
        assert manager.request_scan()
        gate[0] = "blocked before query"
        await manager._scan_task
        assert manager.scan_status == "blocked" and manager._last_scan == previous
        gate[0] = None
        async def blocked_query(fn):
            gate[0] = "blocked during query"
            return fn()
        manager.hass.async_add_executor_job = blocked_query
        assert manager.request_scan()
        await manager._scan_task
        assert manager.scan_status == "blocked" and manager._last_scan == previous
        gate[0] = None
        async def failed_query(fn):
            raise OSError("test")
        manager.hass.async_add_executor_job = failed_query
        assert manager.request_scan()
        await manager._scan_task
        assert manager.scan_status == "error" and manager._last_scan == previous

        # A manual clear resets status, including error/blocked, and retains ignored IDs.
        old = {"sensor.old": {"entity_id": "sensor.old", "record_count": 1}}
        manager._records = old.copy()
        manager._ignored = {"sensor.ignored"}
        issues = []
        manager.sync_issue = lambda: issues.append(bool(manager._records))
        await manager.async_clear_scan()
        assert manager.scan_status == "not_scanned"
        assert not manager._records and manager._last_scan is None
        assert manager._ignored == {"sensor.ignored"}
        assert not issues[-1]
        assert manager._last_error is None and not manager._last_request_blocked

        # Clear during the database query: the old task may finish but cannot publish.
        entered = asyncio.Event()
        resume = asyncio.Event()
        async def slow_query(fn):
            entered.set()
            await resume.wait()
            return old
        manager.hass.async_add_executor_job = slow_query
        assert manager.request_scan()
        await entered.wait()
        await manager.async_clear_scan(source="Migrator")
        assert manager.scan_status == "scanning"
        assert not manager.request_scan()
        resume.set()
        await manager._scan_task
        assert manager.scan_status == "not_scanned"
        assert not manager._records and manager._last_scan is None

        # Clear before a queued scan starts, and after the query fails.
        manager.hass.async_add_executor_job = query
        assert manager.request_scan()
        await manager.async_clear_scan()
        await manager._scan_task
        assert manager.scan_status == "not_scanned"
        entered.clear()
        resume.clear()
        async def slow_failure(fn):
            entered.set()
            await resume.wait()
            raise OSError("old query failed")
        manager.hass.async_add_executor_job = slow_failure
        assert manager.request_scan()
        await entered.wait()
        await manager.async_clear_scan()
        resume.set()
        await manager._scan_task
        assert manager.scan_status == "not_scanned" and manager._last_error is None

        # Clear while a scan waits for a concurrent Ignore List edit to finish.
        entered.clear()
        async def history_query(fn):
            entered.set()
            return old
        manager.hass.async_add_executor_job = history_query
        async with manager._state_lock:
            assert manager.request_scan()
            await entered.wait()
            clear_task = asyncio.create_task(manager.async_clear_scan(source="Migrator"))
            await asyncio.sleep(0)
            assert not clear_task.done() and not manager.request_scan()
        await asyncio.gather(manager._scan_task, clear_task)
        assert manager.scan_status == "not_scanned" and not manager._records
        assert manager._ignored == {"sensor.ignored"} and not issues[-1]

        # A fresh explicit scan after invalidation works normally.
        assert manager.request_scan()
        await manager._scan_task
        assert manager.scan_status == "complete" and manager._records == old
        await manager.async_clear_scan()
        assert manager.scan_status == "not_scanned" and not manager._records

    asyncio.run(exercise_scan_status())

    # Lifecycle filtering uses the real integration helper, not a mock.
    integration_tree = ast.parse((component / "__init__.py").read_text(encoding="utf-8"))
    lifecycle_node = next(node for node in integration_tree.body
                          if isinstance(node, ast.FunctionDef)
                          and node.name == "_registry_change_affects_orphanic")
    lifecycle_scope = {}
    exec(compile(ast.Module(body=[ast.parse("from __future__ import annotations").body[0],
                                  lifecycle_node], type_ignores=[]),
                 "<registry invalidation>", "exec"), lifecycle_scope)
    affects = lifecycle_scope["_registry_change_affects_orphanic"]
    for action in ("create", "remove"):
        assert affects({"action": action, "entity_id": "sensor.test"})
    assert affects({"action": "update", "entity_id": "sensor.new", "old_entity_id": "sensor.old"})
    assert not affects({"action": "update", "entity_id": "sensor.test", "changes": {"icon": "mdi:test"}})
    assert not affects({"action": "update", "entity_id": "sensor.test", "old_entity_id": "sensor.test"})
    assert not affects({"action": "create", "entity_id": None})

    # Exercise the actual cache-clear method; no persistence is allowed.
    manager_node = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                        and node.name == "OrphanicManager")
    clear_node = next(node for node in manager_node.body if isinstance(node, ast.AsyncFunctionDef)
                      and node.name == "async_clear_records")
    clear_scope = {}
    exec(compile(ast.Module(body=[clear_node], type_ignores=[]), "<clear cache>", "exec"), clear_scope)

    async def exercise_clear():
        original = {"sensor.old": {"entity_id": "sensor.old", "record_count": 12},
                    "sensor.keep": {"entity_id": "sensor.keep", "record_count": 9},
                    "sensor.other": {"entity_id": "sensor.other", "record_count": 3}}
        cache = SimpleNamespace(_records=original, _ignored={"sensor.keep"},
                                _last_scan="timestamp", _scan_task=None,
                                _state_lock=asyncio.Lock(), _clear_pending=0)
        events = []
        async def save():
            raise AssertionError("Partial clear must not persist scan results")
        async def trace(message):
            events.append(("trace", message))
        cache._async_save = save
        cache._async_trace = trace
        cache.sync_issue = lambda: events.append(("sync", len(cache._records)))
        clear = clear_scope["async_clear_records"]
        assert not await clear(cache, ["sensor.keep"])
        assert not await clear(cache, [])
        assert await clear(cache, ["sensor.old"])
        remaining = {key: value for key, value in original.items() if key != "sensor.old"}
        assert cache._records == remaining and cache._ignored == {"sensor.keep"}
        assert cache._last_scan == "timestamp"
        assert events == [("sync", 2), ("trace", "CLEAR RECORDS count=1 ids=sensor.old")]
        cache._records = original
        cache._scan_task = SimpleNamespace(done=lambda: False)
        assert not await clear(cache, ["sensor.old"]) and cache._records is original
        cache._scan_task = None
        assert await clear(cache, ["sensor.other"])
        assert "sensor.other" not in cache._records

    asyncio.run(exercise_clear())

    # Load and save the actual manager storage methods with isolated HA stubs.
    storage_nodes = [node for node in manager_ast.body
                     if isinstance(node, ast.AsyncFunctionDef)
                     and node.name in {"async_load", "_async_save", "async_ignore", "async_unignore"}]
    storage_scope = {"_LOGGER": logging.getLogger(__name__)}
    exec(compile(ast.Module(body=storage_nodes, type_ignores=[]), "<Ignore List store>", "exec"),
         storage_scope)

    async def exercise_storage():
        legacy = {"storage_identity": "target", "ignored": ["sensor.keep"],
                  "records": {"sensor.old": {"entity_id": "sensor.old"}},
                  "last_scan": "2026-12-03T10:00:00+00:00"}
        saved = []
        issues = []
        async def load():
            return legacy
        async def save(data):
            saved.append(data)
        cache = SimpleNamespace(_records={}, _ignored=set(), _last_scan=None,
                                _storage_identity="target", _state_lock=asyncio.Lock(),
                                _clear_pending=0,
                                _store=SimpleNamespace(async_load=load, async_save=save))
        cache.sync_issue = lambda: issues.append(bool(cache._records))
        cache._async_save = lambda: storage_scope["_async_save"](cache)
        await storage_scope["async_load"](cache)
        assert cache._records == {} and cache._last_scan is None
        assert cache._ignored == {"sensor.keep"} and issues == [False]
        assert saved == [{"storage_identity": "target", "ignored": ["sensor.keep"]}]
        # A clean store is not rewritten at startup.
        legacy = saved[-1].copy()
        await storage_scope["async_load"](cache)
        assert len(saved) == 1
        # Ignore List changes remain durable, without persisting scan metadata.
        cache._records = {"sensor.old": {"entity_id": "sensor.old"}}
        cache._last_scan = "timestamp"
        async def trace(message):
            pass
        cache._async_trace = trace
        cache.request_scan = lambda: None
        assert await storage_scope["async_ignore"](cache, ["sensor.old"])
        assert saved[-1] == {"storage_identity": "target", "ignored": ["sensor.keep", "sensor.old"]}
        assert await storage_scope["async_unignore"](cache, ["sensor.old"])
        assert saved[-1] == {"storage_identity": "target", "ignored": ["sensor.keep"]}
        # Failed persistence rolls back the Ignore List edit, not scan results.
        async def fail(data):
            raise OSError("store unavailable")
        cache._store.async_save = fail
        try:
            await storage_scope["async_ignore"](cache, ["sensor.old"])
        except OSError:
            pass
        else:
            raise AssertionError("Expected failed Ignore List persistence")
        assert cache._ignored == {"sensor.keep"} and cache._last_scan == "timestamp"
        # Another database's data is not loaded, even if an old Repair exists.
        cache._ignored = set()
        cache._records = {}
        cache._last_scan = None
        cache._storage_identity = "other"
        before = len(saved)
        await storage_scope["async_load"](cache)
        assert not cache._ignored and len(saved) == before and not issues[-1]

    asyncio.run(exercise_storage())

    # Count sensor distinguishes unknown from a successful zero result.
    sensor_tree = ast.parse((component / "sensor.py").read_text(encoding="utf-8"))
    count_class = next(node for node in sensor_tree.body if isinstance(node, ast.ClassDef)
                       and node.name == "OrphanicCountSensor")
    update_node = next(node for node in count_class.body if isinstance(node, ast.AsyncFunctionDef)
                       and node.name == "async_update")
    count_scope = {}
    exec(compile(ast.Module(body=[update_node], type_ignores=[]), "<Orphanic count>", "exec"),
         count_scope)
    async def exercise_count():
        manager = SimpleNamespace(last_scan=None, active_count=0, ignored_count=3)
        sensor = SimpleNamespace(_manager=manager, _key="orphaned")
        await count_scope["async_update"](sensor)
        assert sensor._attr_native_value is None
        manager.last_scan = "timestamp"
        await count_scope["async_update"](sensor)
        assert sensor._attr_native_value == 0
        manager.active_count = 8
        await count_scope["async_update"](sensor)
        assert sensor._attr_native_value == 8
        manager.last_scan = None
        await count_scope["async_update"](sensor)
        assert sensor._attr_native_value is None
        sensor._key = "ignored"
        await count_scope["async_update"](sensor)
        assert sensor._attr_native_value == 3

    asyncio.run(exercise_count())

    # Verify the real helper dynamically reads both sets on every invocation.
    current_node = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef) and node.name == "_current_entity_ids")
    registry = SimpleNamespace(entities={"sensor.disabled": object(), "sensor.both": object()})
    live = ["sun.sun", "sensor.both"]
    hass = SimpleNamespace(states=SimpleNamespace(async_entity_ids=lambda: live))
    helper_scope = {"er": SimpleNamespace(async_get=lambda _: registry)}
    exec(compile(ast.Module(body=[ast.parse("from __future__ import annotations").body[0], current_node],
                            type_ignores=[]), "<current IDs>", "exec"), helper_scope)
    current = helper_scope["_current_entity_ids"]
    assert current(hass) == {"sensor.disabled", "sensor.both", "sun.sun"}
    live.append("sensor.new_yaml")
    assert "sensor.new_yaml" in current(hass)

    # Exercise the actual Settings class with the same isolated flow stubs.
    config_tree = ast.parse((component / "config_flow.py").read_text(encoding="utf-8"))
    options_node = next(node for node in config_tree.body
                        if isinstance(node, ast.ClassDef) and node.name == "EntityHistoryMigratorOptionsFlow")
    options_scope = {**scope, "config_entries": SimpleNamespace(OptionsFlow=Flow), "logging": logging,
                     "section": lambda schema, config: schema,
                     "_settling_delay_schema": lambda: int,
                     "_connection_summary": lambda _: "connection",
                     "describe_connection": lambda *_: ("InfluxDB v2", (
                         "Inherited from the Home Assistant InfluxDB integration.",
                         "URL: test", "Organization: org", "Bucket: bucket", "Verify SSL: No",
                     )),
                     "CONF_TRACE_LOG_ENABLED": "trace_log_enabled",
                     "CONF_MIGRATION_DELAY": "migration_delay_seconds",
                     "CONF_CREATE_DELETION_REPAIR": "create_deletion_repair",
                     "DEFAULT_TRACE_LOG_ENABLED": False,
                     "DEFAULT_MIGRATION_DELAY": 60,
                     "DEFAULT_CREATE_DELETION_REPAIR": False}
    exec(compile(ast.Module(body=[ast.parse("from __future__ import annotations").body[0], options_node],
                            type_ignores=[]), "<options flow>", "exec"), options_scope)
    OptionsFlow = options_scope["EntityHistoryMigratorOptionsFlow"]
    assert issubclass(OptionsFlow, SelectionFlow)
    assert OptionsFlow.async_step_select_all is RepairFlow.async_step_select_all
    assert OptionsFlow._submit_selection is RepairFlow._submit_selection
    assert OptionsFlow._prepare_leaf is RepairFlow._prepare_leaf

    async def exercise_settings():
        manager = Manager(ids)
        flow = OptionsFlow()
        flow.config_entry = SimpleNamespace(entry_id="test", options={"other": 123})
        flow.hass = SimpleNamespace(data={"entity_history_migrator": {"test": {"orphanic": manager}}})
        menu = await flow.async_step_init()
        assert menu["type"] == "menu" and menu["menu_options"] == ["settings", "orphanic_ignored"]
        settings = await flow.async_step_settings()
        assert settings["type"] == "form" and settings["step_id"] == "settings"
        assert list(settings["data_schema"]) == [("general", None), ("migrator", None)]
        general = settings["data_schema"][("general", None)]
        summary = "Database type: InfluxDB v2\nURL: test\nOrganization: org\nBucket: bucket\nVerify SSL: No"
        assert settings["description_placeholders"] == {
            "connection_introduction": "Inherited from the Home Assistant InfluxDB integration.",
        }
        assert list(general) == [("connection_info", summary), ("trace_log_enabled", False)]
        assert general[("connection_info", summary)] == {"multiline": True, "read_only": True}
        inputs = {"general": {"trace_log_enabled": True, "connection_info": "tampered"},
                  "migrator": {"migration_delay_seconds": 90, "create_deletion_repair": True}}
        saved = await flow.async_step_settings(inputs)
        assert saved["data"] == {"other": 123, "trace_log_enabled": True,
                                 "migration_delay_seconds": 90, "create_deletion_repair": True}
        # Missing linked backend still displays the type and warning, not a
        # fictitious inherited connection. Informational input is never saved.
        original_describe = options_scope["describe_connection"]
        options_scope["describe_connection"] = lambda *_: (
            "InfluxDB v2", ("No linked database connection is available.",)
        )
        unavailable = await flow.async_step_settings()
        assert unavailable["description_placeholders"]["connection_introduction"] == "No linked database connection is available."
        assert ("connection_info", "Database type: InfluxDB v2") in unavailable["data_schema"][("general", None)]
        options_scope["describe_connection"] = original_describe
        root = await flow.async_step_orphanic_ignored()
        assert root["type"] == "menu" and flow.config_entry.options == {"other": 123}
        assert root["menu_options"]["domain_sensor"] == "sensor (9)"
        assert list(root["menu_options"])[-2:] == ["select_all", "init"]
        assert root["menu_options"]["select_all"] == "Select All (10)"
        form = await flow.async_step_select_all()
        assert ("entity_ids", tuple(sorted(ids))) in form["data_schema"]
        assert (await flow.async_step_ignored_select_entities({"action": "back"}))["menu_options"] == root["menu_options"]
        menu = await flow.async_step_domain_sensor()
        assert menu["menu_options"]["select_all"] == "Select All (9)"
        form = await flow.async_step_select_all()
        assert ("entity_ids", tuple(sorted(item for item in ids if item.startswith("sensor.")))) in form["data_schema"]
        assert (await flow.async_step_ignored_select_entities({"action": "back"}))["menu_options"] == menu["menu_options"]
        esp_key = next(k for k, label in menu["menu_options"].items() if label == "sensor.esp_ (5)")
        child = await getattr(flow, "async_step_" + esp_key)()
        form = await flow.async_step_select_all()
        assert ("entity_ids", tuple(sorted(item for item in ids if item.startswith("sensor.esp_")))) in form["data_schema"]
        assert (await flow.async_step_ignored_select_entities({"action": "back"}))["menu_options"] == child["menu_options"]
        first_key = next(k for k, label in child["menu_options"].items() if label == "sensor.esp_001_ (2)")
        form = await getattr(flow, "async_step_" + first_key)()
        all_leaf = ("sensor.esp_001_humidity", "sensor.esp_001_temperature")
        assert form["step_id"] == "ignored_select_entities"
        assert form["data_schema"][("entity_ids", all_leaf)]["options"] == [
            {"value": item, "label": f"{item} (125 430)"} for item in all_leaf
        ]
        assert (await flow.async_step_ignored_select_entities({"action": "back"}))["menu_options"] == child["menu_options"]
        await getattr(flow, "async_step_" + first_key)()
        chosen = [all_leaf[0]]
        result = await flow.async_step_ignored_select_entities({"action": "remove", "entity_ids": chosen})
        assert result["type"] == "abort" and result["reason"] == "orphanic_ignore_updated"
        assert manager.saved == chosen and manager.scan_requested and all_leaf[1] in manager.ids

        # Empty selection is never reset to all checked on validation errors.
        manager.ids = ["sensor.first", "sensor.second"]
        form = await flow.async_step_domain_sensor()
        assert ("entity_ids", ("sensor.first", "sensor.second")) in form["data_schema"]
        form = await flow.async_step_ignored_select_entities({"action": "remove", "entity_ids": []})
        assert form["errors"] == {"entity_ids": "invalid_selection"}
        assert ("entity_ids", ()) in form["data_schema"]
        assert (await flow.async_step_ignored_select_entities({"action": "back"}))["step_id"] == "orphanic_ignored"
        assert (await flow.async_step_orphanic_ignored())["menu_options"]["init"] == "← Back"

        # Remove only submitted IDs; a stale selection cannot be committed.
        await flow.async_step_domain_sensor()
        manager.ids.remove("sensor.first")
        assert (await flow.async_step_ignored_select_entities({"action": "remove", "entity_ids": ["sensor.first"]}))["reason"] == "orphanic_stale_selection"
        assert manager.saved == chosen
        manager.ids = []
        assert (await flow.async_step_orphanic_ignored())["step_id"] == "orphanic_empty"

        # Root Select All can submit across domains while honoring deselection.
        manager.ids = list(ids)
        manager.saved = []
        await flow.async_step_orphanic_ignored()
        await flow.async_step_select_all()
        chosen = ["sensor.single", "switch.esp_001_temperature"]
        result = await flow.async_step_ignored_select_entities({"action": "remove", "entity_ids": chosen})
        assert result["reason"] == "orphanic_ignore_updated"
        assert manager.saved == chosen and len(manager.ids) == len(ids) - 2

    asyncio.run(exercise_settings())

    # Test the real read-only status projection and gate with isolated HA stubs.
    status_tree = ast.parse((component / "migrator" / "status.py").read_text(encoding="utf-8"))
    constants_tree = ast.parse((component / "const.py").read_text(encoding="utf-8"))
    status_scope = {"Counter": Counter, "DOMAIN": "entity_history_migrator",
                    "ISSUE_PREFIX": "history_conflict_", "DELETION_ISSUE_FAMILY": "entity_deleted_"}
    for node in constants_tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id.startswith("STATUS_"):
            status_scope[node.targets[0].id] = ast.literal_eval(node.value)
    issues = {}
    status_scope["ir"] = SimpleNamespace(async_get=lambda _: SimpleNamespace(issues=issues))
    nodes = [node for node in status_tree.body if isinstance(node, (ast.Assign, ast.FunctionDef))]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<diagnostic gate>", "exec"), status_scope)
    current = [{"status": "ready", "ready_windows": 4}, {"status": "conflict"}, {"status": "failed"}]
    history = current + [{"status": "completed"}, {"status": "completed"}, {"status": "ignored"}, {"status": "no_source"}]
    requests = {}
    journal = SimpleNamespace(healthy=True, current_entries=lambda _: current, entries=lambda: history,
                              deletion_request=lambda storage, event: requests.get((storage, event)))
    timeline = SimpleNamespace(deletion_events=lambda: [{"id": "delete-1"}])
    counts = status_scope["diagnostic_counts"](journal, timeline)
    assert counts == {"queued": 1, "completed": 2, "skipped": 2, "failed": 1}
    gate = status_scope["blocking_reason"]
    reason = gate(None, journal, timeline, "target")
    assert "Unfinished migrations: 1" in reason and "Failed migrations: 1" in reason and "Unresolved migration conflicts: 1" in reason
    current.clear()
    issues[("entity_history_migrator", "orphanic_detection")] = object()
    assert gate(None, journal, timeline, "target") is None
    issues[("entity_history_migrator", "entity_deleted_1")] = object()
    assert "Open Migrator issues: 1" in gate(None, journal, timeline, "target")
    issues.clear()
    requests[("target", "delete-1")] = {"status": "queued"}
    assert "Unfinished deletion decisions: 1" in gate(None, journal, timeline, "target")
    assert gate(None, journal, timeline, "other") is None
    journal.healthy = False
    assert "Journal storage failed" in gate(None, journal, timeline, "other")


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
    print("Recursive navigation and isolated Repairs flow tests passed")
