"""Isolated history synchronization tests; no HA or database required."""
from __future__ import annotations

import ast
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar, copy_context
from datetime import datetime
from typing import Any
from pathlib import Path
from threading import Event
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4


def extract(path, names, scope):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if getattr(node, "name", None) in names]
    assert len(nodes) == len(names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), scope)
    return scope


def run_tests(component: Path):
    trace_context = ContextVar("history_test", default=None)
    scope = extract(component / "helpers.py", {
        "_async_lock_trace", "async_history_operation", "async_run_write",
    }, {"asyncio": asyncio, "asynccontextmanager": asynccontextmanager,
        "copy_context": copy_context, "monotonic": monotonic, "uuid4": uuid4,
        "DOMAIN": "test", "HISTORY_TRACE": trace_context})
    operation, run_write = scope["async_history_operation"], scope["async_run_write"]
    messages = []

    async def trace_write(message):
        messages.append(message)

    trace = SimpleNamespace(async_write=trace_write, sync_write=messages.append)
    ledger_trace = extract(component / "trace.py", {"trace_ledger_event"},
                           {"HISTORY_TRACE": trace_context})["trace_ledger_event"]
    entry = {
        "registry_entry_id": "registry", "timeline_event_id": "event",
        "record_id": "record", "operation_id": "test", "record_type": "marker",
        "marker": "test", "segment_id": "", "segment_revision": 0, "segment_state": "",
        "logical_entity_id": "sensor.logical", "physical_entity_id": "sensor.physical",
        "start": "2026-12-04T10:00:00+00:00", "stop": "2026-12-04T10:01:00+00:00",
        "created_at": "2026-12-04T10:01:00+00:00", "record_count": 1,
    }

    async def exercise():
        loop = asyncio.get_running_loop()
        hass = SimpleNamespace(data={}, async_add_executor_job=lambda fn, *args:
                               loop.run_in_executor(None, fn, *args))
        active = []
        first, release = asyncio.Event(), asyncio.Event()

        async def caller(name):
            async with operation(hass, trace, f"source={name}", verbose=True):
                assert not active
                active.append(name)
                if name == "Worker":
                    first.set()
                    await release.wait()
                assert await run_write(hass, lambda: trace_context.get()[1]) == trace_context.get()[1]
                active.pop()

        a = asyncio.create_task(caller("Worker"))
        await first.wait()
        b = asyncio.create_task(caller("Registry"))
        c = asyncio.create_task(caller("Repairs"))
        await asyncio.sleep(0)
        assert not b.done() and not c.done()
        c.cancel()
        try:
            await c
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("waiting cancellation swallowed")
        release.set()
        await asyncio.gather(a, b)
        assert not hass.data["test.history_lock"].locked()
        assert any("LOCK WAIT" in m and "Registry" in m for m in messages)
        assert any("LOCK CANCELLED" in m and "phase=waiting" in m for m in messages)

        try:
            async with operation(hass, trace, "source=error", verbose=True):
                raise RuntimeError("test")
        except RuntimeError:
            pass
        assert not hass.data["test.history_lock"].locked()

        # Exercise the actual backend append method with a fake Influx client.
        tree = ast.parse((component / "backends" / "influxdb_flux.py").read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if getattr(node, "name", None) == "InfluxDBFluxBackend")
        append_node = next(node for node in cls.body if getattr(node, "name", None) == "append_ledger_entry")

        class Point:
            def __init__(self, _): pass
            def tag(self, *args): return self
            def field(self, *args): return self
            def time(self, *args): return self

        backend_scope = {"LedgerEntry": Any, "Point": Point, "datetime": datetime,
                         "trace_ledger_event": ledger_trace,
                         "_LEDGER_MEASUREMENT": "test", "SYNCHRONOUS": None}
        exec(compile(ast.Module(body=[append_node], type_ignores=[]),
                     "<ledger append>", "exec"), backend_scope)
        append = backend_scope["append_ledger_entry"]
        writes = []
        client = SimpleNamespace(
            write_api=lambda **_: SimpleNamespace(write=lambda **kw: writes.append(kw)),
            close=lambda: None,
        )
        backend = SimpleNamespace(list_ledger_entries_by_operation=lambda _: [],
                                  ledger_measurement="_ehm_ledger_test",
                                  settings={"bucket": "test", "organization": "test"},
                                  _new_client=lambda: client)
        async with operation(hass, trace, "source=ledger_test", verbose=True):
            op = trace_context.get()[1]
            await run_write(hass, append, backend, entry)
            backend.list_ledger_entries_by_operation = lambda _: [entry]
            await run_write(hass, append, backend, entry)
            backend.list_ledger_entries_by_operation = lambda _: []
            def fail():
                raise OSError("test database outage")
            backend._new_client = fail
            try:
                await run_write(hass, append, backend, entry)
            except OSError:
                pass
            else:
                raise AssertionError("database error swallowed")
            assert len(writes) == 1
            for event in ("LEDGER APPEND", "LEDGER SKIP", "LEDGER ERROR"):
                assert any(m.startswith(f"{event} op={op} ") for m in messages)

        # A broken trace sink must not block an operation or strand its lock.
        async def broken_trace(_):
            raise OSError("trace unavailable")
        failures = []
        bad = SimpleNamespace(async_write=broken_trace, log_failure=lambda: failures.append(True))
        async with operation(hass, bad, "source=bad_trace", verbose=True):
            assert hass.data["test.history_lock"].locked()
        assert len(failures) == 2 and not hass.data["test.history_lock"].locked()

        # Real executor work must drain before any subsequent caller enters.
        started = asyncio.Event()
        unblock = Event()
        exited = Event()

        def blocking_write():
            loop.call_soon_threadsafe(started.set)
            try:
                assert unblock.wait(5)
            finally:
                exited.set()

        async def cancelled_writer():
            async with operation(hass, trace, "source=old_worker", verbose=True):
                await run_write(hass, blocking_write)

        async def reload_writer():
            async with operation(hass, trace, "source=new_worker", verbose=True):
                assert exited.is_set()

        old = asyncio.create_task(cancelled_writer())
        await started.wait()
        old.cancel()
        await asyncio.sleep(0)
        old.cancel()
        new = asyncio.create_task(reload_writer())
        try:
            await asyncio.sleep(0)
            assert not new.done() and not old.done()
            assert hass.data["test.history_lock"].locked()
        finally:
            unblock.set()
        result = await asyncio.gather(old, new, return_exceptions=True)
        assert isinstance(result[0], asyncio.CancelledError) and result[1] is None
        assert not hass.data["test.history_lock"].locked()
        assert any("LOCK CANCELLED" in m and "phase=active" in m for m in messages)

        # Run the actual runtime diagnostic against the production lock helper.
        async def diagnostic_trace(message):
            messages.append(message)

        diagnostic = extract(component / "diagnostics_tests.py", {"async_test_lock_contention"}, {
            "asyncio": asyncio, "monotonic": monotonic, "uuid4": uuid4,
            "HomeAssistant": object, "TraceLog": object, "ServiceResponse": dict,
            "async_history_operation": operation,
        })
        test = diagnostic["async_test_lock_contention"]
        result = await test(hass, trace, 1, 3)
        assert result["result"] == "PASS" and result["peak_active"] == 1
        assert result["completed_tasks"] == 3 and len(result["wait_seconds"]) == 2
        assert all(wait >= 0.9 for wait in result["wait_seconds"].values())
        assert not hass.data["test.history_lock"].locked()
        assert sum("LOCK WAIT" in m and "source=Diagnostics" in m for m in messages) == 2

        # Cancellation cannot leave participants or the shared lock behind.
        before = len(messages)
        running = asyncio.create_task(test(hass, trace, 10, 3))
        async with asyncio.timeout(2):
            while not any("LOCK WAIT" in m for m in messages[before:]):
                await asyncio.sleep(0)
        running.cancel()
        outcomes = await asyncio.gather(running, return_exceptions=True)
        assert isinstance(outcomes[0], asyncio.CancelledError)
        assert not hass.data["test.history_lock"].locked()

        # Deliberately broken lock must not yield a false PASS.
        @asynccontextmanager
        async def no_lock(*args, **kwargs):
            yield

        diagnostic["async_history_operation"] = no_lock
        result = await test(hass, SimpleNamespace(async_write=diagnostic_trace), 1, 3)
        assert result["result"] == "FAIL" and result["peak_active"] > 1

        # Production mode: normal acquire/release are quiet, context still exists.
        before = len(messages)
        async with operation(hass, trace, "source=quiet"):
            assert trace_context.get() is not None
        assert messages[before:] == []

        # Each acquired operation has exactly one release; no overlap.
        current = None
        for line in messages:
            fields = line.split()
            if line.startswith("LOCK ACQUIRED"):
                assert current is None
                current = fields[2]
            elif line.startswith("LOCK RELEASED"):
                assert current == fields[2]
                current = None
        assert current is None

    asyncio.run(asyncio.wait_for(exercise(), 20))

    worker = component / "worker.py"
    source = (component / "migrator" / "manager.py").read_text(encoding="utf-8")
    worker_source = worker.read_text(encoding="utf-8")
    assert source.count("await async_execute_claimed_write(") == 0
    assert worker_source.count("await async_execute_claimed_write(") == 1
    assert worker_source.index("eventor.async_claim_custom_target_for_write") < worker_source.index("eventor.async_claim_delete_for_write") < worker_source.index("eventor.async_claim_ready_for_write")
    assert "async with async_history_operation(" in source
    assert "await self._async_process_analysis(job)" in source
    assert "async with async_history_operation(" in worker_source
    assert 'hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())' in worker_source
    assert 'self._hass.data.setdefault(f"{DOMAIN}.manager_lock", asyncio.Lock())' in source
    assert "async with lock:" in source  # lifetime lock retained
    integration = (component / "__init__.py").read_text(encoding="utf-8")
    assert integration.count("async with async_history_operation(") == 1
    assert source.count("async with async_history_operation(") == 2
    assert source.index("async with async_history_operation(", source.index("async def _async_processing_loop")) < source.index("await self._async_process_request(job)")
    assert worker_source.count("async with async_history_operation(") == 2
    assert integration.index("await migrator.async_reconcile_deletions()") < integration.index("await _async_drain_registry_events()")
    assert integration.index("backend.initialize_ledger") < integration.index("await eventor.async_record_baselines(")
    assert 'source=Startup action=initialize_ledger' in integration
    # Setup timer starts before any backend or store work; Worker retains its
    # independent lifecycle markers, without a second session separator.
    assert integration.index("started = monotonic()") < integration.index("backend = create_backend(")
    assert integration.index("*** SETUP START ***") < integration.index("backend = create_backend(")
    assert integration.index("*** SETUP DONE ***") > integration.index("entry.async_create_background_task(\n        hass,\n        migrator.async_run()")
    assert integration.index("*** SETUP DONE ***") > integration.index("entry.async_create_background_task(\n        hass,\n        async_worker(")
    assert 'trace.async_write("_" * 78' not in source
    # Execute the real unload callback with isolated HA stubs.
    async def verify_unload():
        for success in (True, False):
            events = []
            async def emit(message, *, module):
                assert module == "EHM"
                events.append(message)
            async def platforms(*args):
                events.append("platforms")
                return success
            async def unregister():
                events.append("diagnostics")
            async def stop_monitoring():
                events.append("monitoring_stop")
            async def processing(name):
                try:
                    await asyncio.Future()
                finally:
                    events.append(name)
            tasks = [asyncio.create_task(processing(name)) for name in ("worker_stop", "manager_stop")]
            await asyncio.sleep(0)
            fake_trace = SimpleNamespace(async_write=emit)
            data = {"entry": {"trace": fake_trace, "unregister_diagnostics": unregister,
                              "stop_monitoring": stop_monitoring,
                              "processing_tasks": tasks,
                              "unsubscribe_registry": lambda: events.append("registry"),
                              "unsubscribe_update": lambda: events.append("update")}}
            fake_hass = SimpleNamespace(data={"test": data},
                                       config_entries=SimpleNamespace(async_unload_platforms=platforms))
            scope = extract(component / "__init__.py", {"async_unload_entry"}, {
                "HomeAssistant": object, "ConfigEntry": object, "monotonic": monotonic,
                "DOMAIN": "test", "VERSION": "test", "PLATFORMS": (), "asyncio": asyncio,
                "async_remove_conflict_issues": lambda hass: events.append("issues"),
            })
            assert await scope["async_unload_entry"](fake_hass, SimpleNamespace(entry_id="entry")) is success
            assert events[0].startswith("*** UNLOAD START ***")
            assert events[1] == "platforms"
            assert "duration=" in events[-1]
            if success:
                assert events[2:4] == ["diagnostics", "monitoring_stop"]
                assert set(events[4:6]) == {"worker_stop", "manager_stop"}
                assert events[6:-1] == ["registry", "update", "issues"]
                assert all(task.done() for task in tasks)
                assert events[-1].startswith("*** UNLOAD DONE ***")
                assert "test" not in fake_hass.data
            else:
                assert len(events) == 3 and events[-1].startswith("*** UNLOAD FAILED ***")
                assert "entry" in data and not any(task.done() for task in tasks)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    asyncio.run(verify_unload())
    repairs = (component / "migrator" / "repairs.py").read_text(encoding="utf-8")
    assert repairs.count("async with async_history_operation(") == 1
    assert "await async_run_write(" in repairs
    # Archive target must remain unused by Registry and State Machine.
    class VerificationError(Exception):
        pass
    registry = {}
    states = {}
    guard = extract(worker, {"_require_archive_target_unused"}, {
        "er": SimpleNamespace(async_get=lambda hass: SimpleNamespace(async_get=registry.get)),
        "WriteVerificationError": VerificationError,
    })["_require_archive_target_unused"]
    fake_hass = SimpleNamespace(states=states)
    guard(fake_hass, "sensor.archive")
    for occupied in (registry, states):
        occupied["sensor.archive"] = object()
        try:
            guard(fake_hass, "sensor.archive")
        except VerificationError:
            pass
        else:
            raise AssertionError("claimed archive target accepted")
        occupied.clear()

    scope = extract(component / "helpers.py", {"claimed_job_current"}, {
        "registry_target_is_current": lambda hass, reg, alias: alias == "sensor.current"
    })
    claim = {"registry_entry_id": "id", "timeline_event_id": "revision",
             "new_entity_id": "sensor.current", "status": "migrating"}
    latest = ["revision"]
    timeline = SimpleNamespace(current_rename_revision=lambda _: latest[0])
    journal = SimpleNamespace(status_rows=lambda: [("revision", "id", claim["status"])])
    Eventor = extract(component / "migrator" / "eventor.py", {"Eventor"}, {})["Eventor"]
    eventor = Eventor(timeline, journal)
    check = scope["claimed_job_current"]
    assert check(None, eventor, claim, "migrating")
    latest[0] = "new_revision"
    assert not check(None, eventor, claim, "migrating")
    latest[0] = "revision"
    claim["status"] = "superseded"
    assert not check(None, eventor, claim, "migrating")
    print("PASS  History operation serialization, cancellation, reload, trace pairing and stale claims")


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
