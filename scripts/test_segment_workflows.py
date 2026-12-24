"""Exercise production segment workflow functions against an isolated backend.

The fake backend validates plan/revision/recovery behavior only, not Flux
point content or real HA runtime.
"""
from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime
import hashlib
import logging
from pathlib import Path
import runpy
from types import SimpleNamespace
from typing import TypedDict
from uuid import NAMESPACE_URL, uuid4, uuid5


class Interrupted(BaseException):
    """Simulated interruption after a physical database mutation."""


def run_tests(component: Path):
    model = runpy.run_path(str(component / "migrator" / "segment_model.py"))
    enums = runpy.run_path(str(component / "enums.py"))
    scope = {
        "WorkerInstruction": enums["WorkerInstruction"],
        "UTC": UTC, "datetime": datetime, "hashlib": hashlib, "TypedDict": TypedDict,
        "NAMESPACE_URL": NAMESPACE_URL, "uuid5": uuid5,
        "_LOGGER": logging.getLogger(__name__),
        **{name: model[name] for name in (
            "latest_segment_snapshots", "segment_record_id", "snapshot_from_entry", "validate_snapshot",
        )},
    }

    def execute(path, predicate):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [node for node in tree.body if predicate(node)]
        module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], *nodes],
                            type_ignores=[])
        exec(compile(module, str(path), "exec"), scope)

    execute(component / "migrator" / "ledger.py", lambda node:
            isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.Assign)))
    execute(component / "migrator" / "eventor.py", lambda node: isinstance(node, ast.ClassDef))
    execute(component / "worker.py", lambda node: getattr(node, "name", "") in {
        "WriteVerificationError", "_async_build_write_plan", "_async_process_segment_write",
    })

    class Backend:
        write_enabled = True
        capabilities = SimpleNamespace(supports_delete=True)

        def __init__(self):
            self.rows = []
            self.data = {}
            self.mutations = []
            self.interrupt = None

        def list_ledger_entries_by_segment(self, sid):
            return [row for row in self.rows if row["segment_id"] == sid]

        def list_ledger_entries_by_segments(self, ids):
            return [row for row in self.rows if row["segment_id"] in ids]

        def list_ledger_entries_by_operation(self, op):
            return [row for row in self.rows if row["operation_id"] == op]

        def list_ledger_entries_by_physical(self, alias):
            return [row for row in self.rows if row["physical_entity_id"] == alias]

        def list_ledger_entries_by_logical(self, alias):
            return [row for row in self.rows if row["logical_entity_id"] == alias]

        def list_ledger_entries(self, owner):
            ids = {row["segment_id"] for row in self.rows
                   if row["registry_entry_id"] == owner and row["record_type"] == "segment"}
            return [row for row in self.rows if row["registry_entry_id"] == owner or row["segment_id"] in ids]

        def append_ledger_entry(self, row):
            for existing in self.rows:
                if existing["record_id"] == row["record_id"]:
                    assert all(existing[k] == row[k] for k in row if k != "created_at")
                    return
            if row["record_type"] == "segment":
                scope["latest_segment_states"]([*self.list_ledger_entries_by_segment(row["segment_id"]), row])
            self.rows.append(dict(row))

        def count_records(self, alias, *, start, stop):
            return self.data.get((alias, start, stop), 0)

        def count_measurements(self, alias, *, start, stop):
            return int(bool(self.count_records(alias, start=start, stop=stop)))

        def count_all_history(self, alias):
            return sum(value for (name, _, _), value in self.data.items() if name == alias)

        def copy_records(self, source, target, *, start, stop):
            self.mutations.append(("copy", source, target))
            self.data[target, start, stop] = self.count_records(source, start=start, stop=stop)
            if self.interrupt == ("copy", source):
                self.interrupt = None
                raise Interrupted()

        def delete_records(self, alias, *, start, stop):
            if self.interrupt == ("before_delete", alias):
                self.interrupt = None
                raise Interrupted()
            self.mutations.append(("delete", alias))
            self.data[alias, start, stop] = 0
            if self.interrupt == ("delete", alias):
                self.interrupt = None
                raise Interrupted()

    class Journal:
        healthy = True
        def __init__(self):
            self.completed = False
            self.error = None

        async def async_mark_write_completed(self, revision, timeline):
            self.completed = True
            return True

        async def async_mark_write_failed(self, revision, error):
            self.error = error

    async def executor(fn, *args):
        return fn(*args)

    async def run_write(hass, fn, *args):
        return fn(*args)

    async def trace_write(message):
        pass

    scope.update({
        "_async_run_write": run_write,
        "_registry_target_is_current": lambda *args: True,
        "_require_archive_target_unused": lambda *args: None,
        "_derive_intervals": lambda events: (events[0]["target"], events[0]["intervals"]),
    })
    hass = SimpleNamespace(async_add_executor_job=executor)
    trace = SimpleNamespace(async_write=trace_write)
    start, stop = "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00"
    event_time = "2026-12-03T00:00:00+00:00"

    def seed(backend, alias="sensor.a", owner="owner-a", count=10):
        sid = str(uuid4())
        scope["append_segment_state"](
            backend, registry_entry_id=owner, timeline_event_id="baseline",
            operation_id=str(uuid4()), logical_entity_id=alias, physical_entity_id=alias,
            start=start, stop=stop, record_count=count, segment_id=sid, segment_revision=1,
        )
        backend.data[alias, start, stop] = count
        return sid

    def job(sid, source="sensor.a", target="sensor.b", revision=1, conflict=0, count=10):
        return {
            "registry_entry_id": "owner-a", "timeline_event_id": str(uuid4()),
            "operation_id": str(uuid4()), "new_entity_id": target, "rename_timestamp": event_time,
            "write_expected_records": count, "write_expected_target_records": conflict,
            "custom_target_entity_id": "sensor.archive",
            "analysis_windows": [{
                "entity_id": source, "logical_entity_id": "sensor.a", "start": start, "stop": stop,
                "segment_id": sid, "segment_revision": revision,
                "target_segment_id": str(uuid4()) if conflict else None,
                "source_records": count, "unknown_target_records": conflict,
            }],
        }

    async def process(backend, plan, journal, action="ready"):
        timeline = SimpleNamespace(
            current_rename_revision=lambda owner: plan["timeline_event_id"],
            monitoring_healthy=True,
            lifecycle_events_through=lambda *args: ({
                "target": plan["new_entity_id"],
                "intervals": [{"entity_id": "sensor.a", "start": start, "stop": stop}],
            },),
        )
        await scope["_async_process_segment_write"](hass, scope["Eventor"](timeline, journal), trace, backend, plan, action)

    def latest(backend, sid):
        return scope["latest_segment_states"](backend.list_ledger_entries_by_segment(sid))[sid]

    async def exercise():
        backend = Backend()
        sid = seed(backend)
        plan = job(sid)
        backend.interrupt = ("delete", "sensor.a")
        try:
            await process(backend, plan, Journal())
        except Interrupted:
            pass
        else:
            raise AssertionError("Expected simulated interruption")
        assert backend.count_all_history("sensor.a") == 0
        assert latest(backend, sid)["segment_revision"] == 1
        journal = Journal()
        await process(backend, plan, journal)
        assert journal.completed and not journal.error, journal.error
        assert latest(backend, sid)["segment_revision"] == 2
        assert latest(backend, sid)["physical_entity_id"] == "sensor.b"
        assert latest(backend, sid)["operation_id"] == plan["operation_id"]
        before = (len(backend.rows), len(backend.mutations))
        again = Journal()
        await process(backend, plan, again)
        assert again.completed and before == (len(backend.rows), len(backend.mutations))
        # A committed segment's former alias must not be deleted again,
        # even if new data happens to have exactly the approved record count.
        backend.data["sensor.a", start, stop] = 10
        stale = Journal()
        await process(backend, plan, stale)
        assert not stale.completed and "Data changed after the segment was committed" in stale.error
        assert backend.count_all_history("sensor.a") == 10
        assert before == (len(backend.rows), len(backend.mutations))
        backend.data["sensor.a", start, stop] = 0
        next_plan = job(sid, source="sensor.b", target="sensor.c", revision=2)
        again = Journal()
        await process(backend, next_plan, again)
        assert again.completed and latest(backend, sid)["segment_revision"] == 3, again.error
        assert latest(backend, sid)["logical_entity_id"] == "sensor.a"
        assert backend.count_all_history("sensor.c") == 10

        backend = Backend()
        sid = seed(backend)
        plan = job(sid)
        backend.interrupt = ("copy", "sensor.a")
        try:
            await process(backend, plan, Journal())
        except Interrupted:
            pass
        else:
            raise AssertionError("Expected simulated interruption")
        journal = Journal()
        await process(backend, plan, journal)
        assert not journal.completed and "lacks verification evidence" in journal.error
        assert backend.count_all_history("sensor.a") == 10
        assert all(mutation[0] != "delete" for mutation in backend.mutations)

        # Interrupt at durable checkpoints, then resume with the identical plan.
        original_append = Backend.append_ledger_entry
        for action, checkpoint in (
            ("ready", "copy_count_verified:"),
            ("ready", "migration_complete"),
            ("custom_target", "archive_copy_count_verified:"),
            ("custom_target", "target_cleared:"),
        ):
            backend = Backend()
            sid = seed(backend)
            plan = job(sid, conflict=3 if action == "custom_target" else 0)
            if action == "custom_target":
                backend.data["sensor.b", start, stop] = 3
            def append_then_interrupt(row):
                original_append(backend, row)
                if row["marker"].startswith(checkpoint):
                    backend.append_ledger_entry = lambda row: original_append(backend, row)
                    raise Interrupted()
            backend.append_ledger_entry = append_then_interrupt
            try:
                await process(backend, plan, Journal(), action)
            except Interrupted:
                pass
            else:
                raise AssertionError(f"Expected interruption at {checkpoint}")
            resumed = Journal()
            await process(backend, plan, resumed, action)
            assert resumed.completed and not resumed.error, resumed.error
            assert latest(backend, sid)["segment_revision"] == 2
            assert latest(backend, sid)["operation_id"] == plan["operation_id"]
            assert backend.count_all_history("sensor.a") == 0
            assert backend.count_all_history("sensor.b") == 10
            assert backend.count_all_history("sensor.archive") == (3 if action == "custom_target" else 0)
            assert backend.mutations.count(("copy", "sensor.a", "sensor.b")) == 1
            if action == "custom_target":
                assert backend.mutations.count(("copy", "sensor.b", "sensor.archive")) == 1

        # A crash with durable deletion intent but still-populated source
        # is ambiguous: the source might have been recreated. Do not retry DELETE.
        backend = Backend()
        sid = seed(backend)
        plan = job(sid)
        backend.interrupt = ("before_delete", "sensor.a")
        try:
            await process(backend, plan, Journal())
        except Interrupted:
            pass
        else:
            raise AssertionError("Expected simulated interruption")
        journal = Journal()
        await process(backend, plan, journal)
        assert not journal.completed and "prior deletion intent" in journal.error
        assert backend.count_all_history("sensor.a") == 10
        assert all(mutation[0] != "delete" for mutation in backend.mutations)

        for action in ("delete", "custom_target"):
            backend = Backend()
            sid = seed(backend)
            plan = job(sid, conflict=3)
            backend.data["sensor.b", start, stop] = 3
            journal = Journal()
            await process(backend, plan, journal, action)
            assert journal.completed and not journal.error, journal.error
            terminal = latest(backend, plan["analysis_windows"][0]["target_segment_id"])
            assert terminal["registry_entry_id"] == "unknown"
            assert terminal["segment_state"] == ("deleted" if action == "delete" else "archived")
            assert terminal["record_count"] == (0 if action == "delete" else 3)
            assert latest(backend, sid)["segment_revision"] == 2
            assert backend.count_all_history("sensor.b") == 10
            assert backend.count_all_history("sensor.archive") == (0 if action == "delete" else 3)
            before = len(backend.rows), len(backend.mutations)
            retry = Journal()
            await process(backend, plan, retry, action)
            assert retry.completed and before == (len(backend.rows), len(backend.mutations)), retry.error

        backend = Backend()
        plan = job(None, revision=0, conflict=3, count=0)
        backend.data["sensor.b", start, stop] = 3
        journal = Journal()
        await process(backend, plan, journal, "delete")
        assert journal.completed and not backend.count_all_history("sensor.b"), journal.error
        assert all(row["registry_entry_id"] == "unknown" for row in backend.rows
                   if row["record_type"] == "segment")

        backend = Backend()
        sid = seed(backend)
        seed(backend, alias="sensor.b", owner="owner-b", count=3)
        plan = job(sid, conflict=3)
        journal = Journal()
        await process(backend, plan, journal, "delete")
        assert not journal.completed and "protected Ledger segment" in journal.error
        assert not backend.mutations

        backend = Backend()
        sid = seed(backend)
        event = {"event_type": "delete", "id": "delete-one", "registry_entry_id": "owner-a",
                 "entity_id": "sensor.a", "event_timestamp": event_time}
        scope["keep_deletion_history"](backend, event, str(uuid4()))
        assert latest(backend, sid)["segment_revision"] == 1
        assert scope["deletion_decision_state"](backend, event) == "keep_complete"
        event = {**event, "id": "delete-two"}
        approved = scope["deletion_history_segments"](backend, event)
        operation_id = str(uuid4())
        backend.interrupt = ("delete", "sensor.a")
        try:
            scope["delete_deletion_history"](backend, event, approved, operation_id)
        except Interrupted:
            pass
        else:
            raise AssertionError("Expected simulated deletion interruption")
        scope["delete_deletion_history"](backend, event, approved, operation_id)
        assert latest(backend, sid)["segment_revision"] == 2
        assert latest(backend, sid)["segment_state"] == "deleted"
        assert scope["deletion_decision_state"](backend, event) == "delete_complete"
        assert not backend.count_all_history("sensor.a")
        assert not scope["deletion_history_segments"](backend, event)

        journal = Journal()
        await scope["_async_process_segment_write"](hass, scope["Eventor"](None, journal), trace, backend, plan, "merge")
        assert journal.error and "Merge is disabled" in journal.error
        for invalid in ("bogus", enums["WorkerInstruction"].DELETE_HISTORY,
                        enums["WorkerInstruction"].KEEP_HISTORY):
            journal = Journal()
            await scope["_async_process_segment_write"](hass, scope["Eventor"](None, journal), trace, backend, plan, invalid)
            assert journal.error and "Unsupported segment operation" in journal.error

    asyncio.run(exercise())
    print("PASS  Segment Worker plans, repeated Rename, conflict outcomes, Keep/Delete and crash recovery")


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
