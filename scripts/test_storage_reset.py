"""Native HA imports with isolated temporary metadata and backend doubles."""
from __future__ import annotations

import asyncio
import json
from inspect import signature
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from homeassistant.config_entries import ConfigEntryState
from custom_components.entity_history_migrator import storage_reset as reset
from custom_components.entity_history_migrator.repairs import async_create_fix_flow


class Backend:
    storage_identity = "fixture-target"
    target_name = "disposable"
    ledger_measurement = "_ehm_ledger_" + "a" * 32

    def __init__(self):
        self.version = 1
        self.data = "fixture CSV with initialization and records"
        self.resets = 0
        self.pending = False

    def ledger_schema_version(self):
        return self.version

    def has_ledger_records(self):
        return self.version is not None

    def assert_ledger_reset_safe(self):
        if self.pending:
            raise ValueError("unfinished Ledger operation")

    def export_ledger(self):
        return self.data

    def ledger_export_matches(self, expected):
        return expected == self.data

    def reset_ledger(self, expected):
        assert self.ledger_export_matches(expected)
        self.assert_ledger_reset_safe()
        self.resets += 1
        self.version, self.data = None, ""


def envelope(directory, name, version, data):
    key, _ = reset._LOCAL[name]
    path = directory / key
    raw = json.dumps({"key": key, "version": version, "minor_version": 1, "data": data}).encode()
    path.write_bytes(raw)
    return path, raw


def reject(action):
    try:
        action()
    except (ValueError, OSError):
        return
    raise AssertionError("Unsafe reset was accepted")


def make_fixture(directory):
    backend = Backend()
    states = {}
    for name, data in (
        ("Timeline", [{"event_type": "rename"}]),
        ("Journal", {"entries": [{"status": "completed", "write_attempts": 1}],
                     "deletion_requests": []}),
        ("Monitoring", {"running": False}),
        ("Orphanic", {"ignored": ["sensor.keep"], "storage_identity": "fixture-target"}),
    ):
        states[name] = envelope(directory, name, 1, data)
    return backend, states


def test_plans():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        directory = root / ".storage"
        directory.mkdir()
        backend, states = make_fixture(directory)
        plan = reset.inspect_storage(directory, backend)
        assert set(plan.scope) == {"Timeline", "Journal", "Monitoring", "Ledger"}
        assert backend.resets == 0
        assert all(path.read_bytes() == raw for path, raw in states.values())

        # Newer versions are blocked, never downgraded by deletion.
        path, raw = states["Orphanic"]
        envelope(directory, "Orphanic", 99, {})
        reject(lambda: reset.inspect_storage(directory, backend))
        path.write_bytes(raw)

        # Unfinished operations, changed approvals, missing marker and backup failures.
        backend.pending = True
        reject(lambda: reset.inspect_storage(directory, backend))
        backend.pending = False
        path, raw = states["Journal"]
        envelope(directory, "Journal", 1, {"entries": [{"status": "migrating", "write_attempts": 1}],
                                          "deletion_requests": []})
        reject(lambda: reset.inspect_storage(directory, backend))
        path.write_bytes(raw)
        backend.version = None
        reject(lambda: reset.inspect_storage(directory, backend))
        backend.version = 1
        path, raw = states["Timeline"]
        path.write_bytes(raw + b"\n")
        reject(lambda: reset.execute_reset(directory, root / "backup", backend, plan, backend.data))
        path.write_bytes(raw)
        reject(lambda: reset.execute_reset(directory, root / "backup", backend, plan, "stale export"))
        with patch.object(reset, "_write_backup", side_effect=OSError("test backup failure")):
            reject(lambda: reset.execute_reset(directory, root / "backup", backend, plan, backend.data))
        assert backend.resets == 0
        assert all(path.read_bytes() == raw for path, raw in states.values())

        unrelated = directory / "core.entity_registry"
        unrelated.write_bytes(b"untouched")
        export = backend.data
        backup = reset.execute_reset(directory, root / "backup", backend, plan, export)
        for name, (path, raw) in states.items():
            if name in plan.scope:
                assert not path.exists()
                assert (backup / path.name).read_bytes() == raw
            else:
                assert path.read_bytes() == raw
                assert not (backup / path.name).exists()
        assert (backup / (backend.ledger_measurement + ".csv")).read_text() == export
        assert unrelated.read_bytes() == b"untouched"
        assert backend.resets == 1
        assert not reset.inspect_storage(directory, backend).scope
        # Independently versioned stores do not reset the other cohort.
        versions = dict(reset._REQUIRED)
        versions["Journal"] = 4
        assert set(reset.reset_scope(versions)) == {"Timeline", "Journal", "Monitoring", "Ledger"}
        versions = dict(reset._REQUIRED)
        versions["Monitoring"] = 1
        assert not reset.reset_scope(versions)
        with patch.dict(reset._REQUIRED, {"Monitoring": 2, "Orphanic": 2}):
            assert set(reset.reset_scope(versions)) == {"Monitoring", "Orphanic"}
        print("PASS independent schemas, reset dependencies, missing/future/pending guards, stale plan, backup failure, verified backup and unrelated-file preservation")


async def test_flow():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        directory = root / ".storage"
        directory.mkdir()
        backend, states = make_fixture(directory)
        entry = SimpleNamespace(entry_id="fixture", domain=reset.DOMAIN,
                                state=ConfigEntryState.SETUP_ERROR)
        reloaded = []
        async def reload_entry(entry_id):
            reloaded.append(entry_id)
            entry.state = ConfigEntryState.LOADED
            return True
        hass = SimpleNamespace(
            data={}, config=SimpleNamespace(path=lambda *parts: str(root.joinpath(*parts))),
            config_entries=SimpleNamespace(async_get_entry=lambda _: entry, async_reload=reload_entry),
            async_add_executor_job=lambda fn, *args: asyncio.get_running_loop().run_in_executor(None, fn, *args),
        )
        with patch.object(reset.ir, "async_create_issue") as issue, \
             patch.object(reset.ir, "async_delete_issue"), \
             patch.object(reset, "create_backend", return_value=backend), \
             patch.object(reset, "async_get_instance_id", return_value="a" * 32):
            assert not await reset.async_storage_preflight(hass, entry, backend)
            assert issue.call_args.kwargs["is_fixable"]
            assert issue.call_args.kwargs["translation_key"] == "storage_schema"
            flow = await async_create_fix_flow(hass, reset.ISSUE_ID,
                                              {"repair_type": "storage_schema", "entry_id": entry.entry_id})
            assert isinstance(flow, reset.StorageResetRepairFlow)
            # Verify actual native method contract before mocking the flow result.
            signature(flow.async_create_entry).bind(data={})
            flow.hass = hass
            flow.data = {"entry_id": entry.entry_id}
            with patch.object(flow, "async_show_menu", side_effect=lambda **kw: kw), \
                 patch.object(flow, "async_create_entry", side_effect=lambda *, data: {"data": data}):
                preview = await flow.async_step_init()
                assert preview["menu_options"] == ["confirm_reset"]
                assert backend.resets == 0 and not reloaded
                assert all(path.read_bytes() == raw for path, raw in states.values())
                await flow.async_step_confirm_reset()
            assert backend.resets == 1 and reloaded == [entry.entry_id]
            assert states["Orphanic"][0].read_bytes() == states["Orphanic"][1]
            assert await reset.async_storage_preflight(hass, entry, backend)
    print("PASS failed-setup issue, Repair dispatch, read-only preview, confirmation, reset and reload (isolated HA interfaces)")


if __name__ == "__main__":
    test_plans()
    asyncio.run(test_flow())
