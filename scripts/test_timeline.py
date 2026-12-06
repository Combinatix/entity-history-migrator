"""Run the production Timeline diagnostic routines without HA or a database."""

from __future__ import annotations

import ast
import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal, NotRequired, TypedDict
from uuid import uuid4


def run_tests(component):
    scope = {
        "asyncio": asyncio, "json": json, "uuid4": uuid4, "Any": Any, "datetime": datetime,
        "Literal": Literal, "NotRequired": NotRequired, "TypedDict": TypedDict,
        "HomeAssistant": object, "TIMELINE_STORAGE_VERSION": 1, "UTC": UTC, "timedelta": timedelta,
        "TIMELINE_STORAGE_KEY": "isolated.timeline",
        "MONITORING_STORAGE_KEY": "isolated.monitoring", "MONITORING_STORAGE_VERSION": 1,
    }

    def execute(path, predicate):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [node for node in tree.body if predicate(node)]
        module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], *nodes],
                            type_ignores=[])
        exec(compile(module, str(path), "exec"), scope)

    execute(component / "migrator" / "timeline.py", lambda n:
            isinstance(n, ast.ClassDef))
    execute(component / "migrator" / "monitoring.py", lambda n: isinstance(n, ast.ClassDef))
    execute(component / "migrator" / "ownership.py", lambda n:
            isinstance(n, (ast.Assign, ast.ClassDef, ast.FunctionDef)))
    execute(component / "diagnostics_tests.py", lambda n:
            isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and (n.name in {"DiagnosticFailure", "_require", "_DiagnosticTimelineStore", "_timeline_timestamp"}
                 or n.name.startswith(("async_test_timeline_", "async_test_monitoring_"))))

    # Current-format Journal admission and crash recovery without HA storage.
    execute(component / "const.py", lambda n:
            isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and
            (t.id.startswith("STATUS_") or t.id == "JOURNAL_SCHEMA") for t in n.targets))
    execute(component / "migrator" / "journal.py", lambda n:
            isinstance(n, ast.ClassDef) and n.name == "ProcessingJournal")

    # Exercise the production Ledger audit filtering and write-plan admission
    # without any database or Home Assistant runtime.
    execute(component / "migrator" / "ledger.py", lambda n:
            (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_TRACKED_KINDS" for t in n.targets))
            or (isinstance(n, ast.FunctionDef) and n.name == "latest_segment_states"))
    execute(component / "worker.py", lambda n:
            isinstance(n, ast.ClassDef) and n.name == "WriteVerificationError"
            or isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_build_write_plan")

    async def run():
        for group, names in (
            ("timeline", ("lifecycle", "identity_reuse", "baseline", "intervals", "persistence")),
            ("monitoring", ("lifecycle", "recovery", "gaps", "persistence")),
        ):
            for name in names:
                result = await scope[f"async_test_{group}_{name}"](None, None, "isolated")
                assert result["isolated"] is True

        Journal = scope["ProcessingJournal"]
        journal = Journal.__new__(Journal)
        journal._lock = asyncio.Lock()
        journal._entries = []
        journal._deletion_requests = []
        store = scope["_DiagnosticTimelineStore"]()
        journal._store = store
        await store.async_save({"schema": "timeline-processing-v1", "entries": []})
        try:
            await journal.async_load()
        except ValueError:
            pass
        else:
            raise AssertionError("Legacy Journal accepted")
        await store.async_save({"schema": scope["JOURNAL_SCHEMA"], "entries": [],
                                "deletion_requests": []})
        await journal.async_load()
        timeline = SimpleNamespace(
            latest_rename_revision=lambda registry: registry,
            rename_grouped=lambda: {},
            deletion_events=lambda: (),
        )
        for operation, status, claim, source, target in (
            ("ready", "ready", "ready", 10, 0),
            ("merge", "approved_merge", "merge", 10, 2),
            ("delete", "approved_delete", "delete", 0, 2),
            ("custom_target", "approved_custom_target", "custom_target", 0, 2),
        ):
            row = {"registry_entry_id": operation, "timeline_event_id": operation,
                   "rename_timestamp": "2026-01-01T01:00:00+00:00", "status": status,
                   "source_records": source, "unknown_target_records": target,
                   "merge_allowed": True, "custom_target_entity_id": "counter.archive"}
            journal._entries = [row]
            claimed = await getattr(journal, f"async_claim_{claim}_for_write")(timeline)
            assert claimed["status"] == "migrating" and claimed["write_operation"] == operation
            assert claimed["write_attempts"] == 1 and claimed["write_expected_records"] == source
            if operation in {"delete", "custom_target"}:
                assert claimed["write_expected_target_records"] == target
            assert await getattr(journal, f"async_claim_{claim}_for_write")(timeline) is None
            # A normal restart must restore the operation, not discard its approval.
            timeline.rename_grouped = lambda: {operation: ({"id": operation},)}
            await journal.async_reconcile(timeline)
            assert journal._entries[0]["status"] == status
            assert journal._entries[0]["write_attempts"] == 1

        known = {"entity_id": "counter.old", "start": "2026-01-01T01:00:00+00:00",
                 "stop": "2026-01-01T02:00:00+00:00", "baseline": False}
        plan = {"entity_id": "counter.physical", "logical_entity_id": "counter.old",
                "start": known["start"], "stop": known["stop"],
                "source_records": 10, "unknown_target_records": 0}
        build = scope["_async_build_write_plan"]
        assert await build(None, None, {"analysis_windows": [plan]}, "counter.new", [known]) == [plan]
        try:
            await build(None, None, {"analysis_windows": [plan]}, "counter.new", [])
        except scope["WriteVerificationError"]:
            pass
        else:
            raise AssertionError("Persisted approval outside Known coverage accepted")
        try:
            await build(None, None, {"write_attempts": 1}, "counter.new", [known])
        except scope["WriteVerificationError"]:
            pass
        else:
            raise AssertionError("Missing approval plan reconstructed")
        marker = {"kind": "deleted", "operation_id": "deleted-marker:test",
                  "start": known["stop"], "stop": known["stop"], "created_at": known["stop"]}
        segment = {"kind": "observed", "operation_id": "observed:test",
                   "start": known["start"], "stop": known["stop"], "created_at": known["stop"]}
        # Without a monitoring session, a closed interval is Unknown, never Known.
        _, intervals, unknown = scope["derive_interval_coverage"]([
            {"event_type": "baseline", "entity_id": "counter.old", "event_timestamp": known["start"]},
            {"event_type": "rename", "previous_entity_id": "counter.old", "entity_id": "counter.new", "event_timestamp": known["stop"]},
        ])
        assert len(intervals) == 1 and intervals[0]["stop"] is None and len(unknown) == 1
        assert scope["latest_segment_states"]([marker, segment]) == {
            (known["start"], known["stop"]): segment,
        }

    asyncio.run(run())
