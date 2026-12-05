"""Run the production Timeline diagnostic routines without HA or a database."""

from __future__ import annotations

import ast
import asyncio
import json
from datetime import datetime
from typing import Any, Literal, NotRequired, TypedDict
from uuid import uuid4


def run_tests(component):
    scope = {
        "asyncio": asyncio, "json": json, "uuid4": uuid4, "Any": Any, "datetime": datetime,
        "Literal": Literal, "NotRequired": NotRequired, "TypedDict": TypedDict,
        "HomeAssistant": object, "TIMELINE_STORAGE_VERSION": 1,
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
        marker = {"kind": "deleted", "operation_id": "deleted-marker:test",
                  "start": known["stop"], "stop": known["stop"], "created_at": known["stop"]}
        segment = {"kind": "observed", "operation_id": "observed:test",
                   "start": known["start"], "stop": known["stop"], "created_at": known["stop"]}
        assert scope["latest_segment_states"]([marker, segment]) == {
            (known["start"], known["stop"]): segment,
        }

    asyncio.run(run())
