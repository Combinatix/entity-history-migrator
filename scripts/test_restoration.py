"""Exercise real Restoration, Journal and deletion scope methods with isolated stubs."""

from __future__ import annotations

import ast
from copy import deepcopy
import asyncio
from collections.abc import Callable
import logging
from pathlib import Path
import runpy
from types import SimpleNamespace
from typing import Any, Literal
from uuid import uuid4


def extract(path, names, scope, class_name=None):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    body = tree.body
    if class_name:
        body = next(node.body for node in body if isinstance(node, ast.ClassDef)
                    and node.name == class_name)
    nodes = [node for node in body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and node.name in names]
    assert len(nodes) == len(names)
    module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], *nodes],
                        type_ignores=[])
    exec(compile(module, str(path), "exec"), scope)
    return scope


def run_tests(component: Path):
    logger = logging.getLogger(__name__)
    RepairDecision = runpy.run_path(str(component / "enums.py"))["RepairDecision"]
    completed = extract(component / "migrator" / "ledger.py", {"completed_deletion_ids"}, {
        "_DELETION_DECISION_KINDS": {"deleted_keep_complete": "keep_complete",
                                     "deleted_delete_complete": "delete_complete"},
    })["completed_deletion_ids"]
    rows = [{"timeline_event_id": event, "marker": kind} for event, kind in (
        ("keep", "deleted"), ("keep", "deleted_keep_complete"),
        ("delete", "deleted"), ("delete", "deleted_delete_complete"),
        ("pending", "deleted"), ("pending", "deleted_delete_pending"),
        ("missing", "deleted_keep_complete"), ("unresolved", "deleted"),
    )]
    assert completed(rows) == {"keep", "delete"}
    assert completed([]) == set()
    life = extract(component / "migrator" / "timeline.py", {"_set_events", "grouped", "restoration_for_deletion"}, {},
                   "EntityTimeline")
    Timeline = type("Timeline", (), {name: life[name] for name in ("_set_events", "grouped", "restoration_for_deletion")})
    journal_methods = {"deletion_request", "async_deletion_request_snapshot",
                       "async_enqueue_deletion_request", "_async_replace_deletion_request"}
    js = extract(component / "migrator" / "journal.py", journal_methods, {"uuid4": uuid4, "deepcopy": deepcopy, "RepairDecision": RepairDecision}, "ProcessingJournal")
    Journal = type("Journal", (), {name: js[name] for name in journal_methods})
    repairs_path = component / "migrator" / "repairs.py"
    closed = []
    decision = [None]
    async def executor(fn, *args):
        return fn(*args)
    def decision_state(*args):
        if isinstance(decision[0], Exception):
            raise decision[0]
        return decision[0]
    scope = extract(repairs_path, {"async_close_restored_deletion"}, {
        "_LOGGER": logger, "deletion_decision_state": decision_state,
        "async_remove_deletion_issue": lambda hass, event: closed.append(event["id"]),
    })
    close = scope["async_close_restored_deletion"]
    flow_scope = extract(repairs_path, {"_async_queue_decision"}, {
        **scope, "_LOGGER": logger, "RepairDecision": RepairDecision,
    }, "EntityDeletionRepairFlow")
    submit = flow_scope["_async_queue_decision"]

    def fact(id, kind, timestamp, registry="same", alias="counter.test"):
        return {"id": id, "event_type": kind, "event_timestamp": timestamp,
                "registry_entry_id": registry, "entity_id": alias}
    d1 = fact("d1", "delete", "2026-12-04T10:00:00+00:00")
    restore = fact("r1", "restore", "2026-12-04T10:00:10+00:00")
    rename = fact("n1", "rename", "2026-12-04T10:00:15+00:00", alias="counter.new")
    d2 = fact("d2", "delete", "2026-12-04T10:01:00+00:00", alias="counter.new")
    other_restore = fact("r_other", "restore", "2026-12-04T10:00:08+00:00", registry="different")
    timeline = Timeline()
    timeline._set_events([d1, other_restore])
    assert timeline.restoration_for_deletion(d1) is None
    timeline._set_events([*timeline._events, restore, rename, d2])
    assert timeline.restoration_for_deletion(d1) == restore
    assert timeline.restoration_for_deletion(d2) is None
    assert timeline.restoration_for_deletion(rename) is None

    backend = SimpleNamespace(storage_identity="target", write_enabled=True,
                              capabilities=SimpleNamespace(supports_delete=True))
    hass = SimpleNamespace(async_add_executor_job=executor)
    j = Journal()
    Eventor = extract(component / "migrator" / "eventor.py", {"Eventor"}, {})["Eventor"]
    eventor = Eventor(timeline, j)
    def request(event=d1, status="queued", operation="delete", storage="target"):
        return {"storage_identity": storage, "event_id": event["id"],
                "registry_entry_id": event["registry_entry_id"],
                "decision": operation, "status": status, "approved": []}
    async def save(**kwargs):
        return None

    async def exercise():
        j._lock = asyncio.Lock()
        j._deletion_requests = []
        j._async_save_locked = save
        for invalid in ("bogus", RepairDecision.ARCHIVE, RepairDecision.IGNORE, RepairDecision.MERGE):
            try:
                await j.async_enqueue_deletion_request(request(operation=invalid))
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid deletion approval accepted")
            assert not j._deletion_requests
        for valid in (RepairDecision.KEEP, RepairDecision.DELETE):
            assert await j.async_enqueue_deletion_request(request(operation=valid))
            assert type(j._deletion_requests[0]["decision"]) is str
            assert j._deletion_requests[0]["decision"] == valid.value
            j._deletion_requests = []
        # A restore closes an old issue even after later rename/deletion.
        assert await close(hass, eventor, backend, d1)
        assert closed == ["d1"]
        assert not await close(hass, eventor, backend, d2)
        assert closed == ["d1"]
        # Repeated reconciliation at startup is harmless.
        assert await close(hass, eventor, backend, d1)
        for status in ("queued", "review", "failed"):
            for operation in ("delete", "keep"):
                j._deletion_requests = [request(status=status, operation=operation)]
                before = len(closed)
                assert not await close(hass, eventor, backend, d1)
                assert len(closed) == before
                assert j._deletion_requests[0]["status"] == status
        j._deletion_requests = [request(storage="other")]
        assert await close(hass, eventor, backend, d1)
        j._deletion_requests = []
        for state in ("delete_pending", "keep_pending", OSError("database unavailable")):
            decision[0] = state
            before = len(closed)
            assert not await close(hass, eventor, backend, d1)
            assert len(closed) == before
        for state in ("delete_complete", "keep_complete", None):
            decision[0] = state
            assert await close(hass, eventor, backend, d1)

        # A stale dialog cannot create a new approval after restoration.
        flow = SimpleNamespace(hass=hass, _storage_identity="target", _approved=[],
            _loaded_data=lambda: (None, eventor, backend, d1),
            async_abort=lambda **kw: kw["reason"],
            async_create_entry=lambda **kw: "accepted")
        assert await submit(flow, "delete") == "entity_restored"
        assert await submit(flow, "keep") == "entity_restored"
        assert not j._deletion_requests
        assert not await j.async_enqueue_deletion_request(
            request(), allow_new=lambda: timeline.restoration_for_deletion(d1) is None)
        assert not j._deletion_requests
        # An approved review request can still be resubmitted.
        j._deletion_requests = [request(status="review")]
        assert await submit(flow, "delete") == "accepted"
        assert j._deletion_requests[0]["status"] == "queued"

        # Approval admitted before restore is being persisted when restore arrives.
        j._deletion_requests = []
        timeline._set_events([d1])
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow_save(**kwargs):
            entered.set()
            await release.wait()
        j._async_save_locked = slow_save
        approval = asyncio.create_task(j.async_enqueue_deletion_request(
            request(), allow_new=lambda: timeline.restoration_for_deletion(d1) is None))
        await entered.wait()
        timeline._set_events([*timeline._events, restore])
        closure = asyncio.create_task(close(hass, eventor, backend, d1))
        await asyncio.sleep(0)
        assert not closure.done()
        release.set()
        assert await approval
        assert not await closure
        assert j._deletion_requests[0]["status"] == "queued"

        # Restore occurs while a new approval is waiting for the Journal lock.
        j._deletion_requests = []
        timeline._set_events([d1])
        j._async_save_locked = save
        async with j._lock:
            approval = asyncio.create_task(j.async_enqueue_deletion_request(
                request(), allow_new=lambda: timeline.restoration_for_deletion(d1) is None))
            await asyncio.sleep(0)
            timeline._set_events([*timeline._events, restore])
        assert not await approval
        assert await close(hass, eventor, backend, d1)
        assert not j._deletion_requests

    asyncio.run(exercise())

    # Confirm the existing physical deletion scope excludes post-deletion data.
    before = {"segment_state": "normal", "segment_id": "before", "segment_revision": 1,
              "registry_entry_id": "same", "logical_entity_id": "counter.test", "physical_entity_id": "counter.test",
              "start": "2026-12-04T09:00:00+00:00", "stop": d1["event_timestamp"]}
    after = {**before, "segment_id": "after", "start": restore["event_timestamp"], "stop": d2["event_timestamp"]}
    calls = []
    physical = SimpleNamespace(list_ledger_entries=lambda _: [before, after],
        count_records=lambda entity_id, **kw: calls.append((entity_id, kw)) or 5,
        count_measurements=lambda *args, **kw: 1)
    ledger = extract(component / "migrator" / "ledger.py", {"deletion_history_segments"},
                     {"latest_segment_states": lambda entries: {str(i): e for i, e in enumerate(entries)}})
    result = ledger["deletion_history_segments"](physical, d1)
    assert len(result) == 1 and result[0]["stop"] == d1["event_timestamp"]
    assert len(calls) == 1 and calls[0][1]["stop"] == d1["event_timestamp"]
    print("PASS  Restoration exact event pairing, old Repair, stale confirmation, durable approval races and post-restore history protection")


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
