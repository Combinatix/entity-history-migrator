"""Run the production Timeline diagnostic routines without HA or a database."""

from __future__ import annotations

import ast
import asyncio
import json
from typing import Any, Literal, NotRequired, TypedDict
from uuid import uuid4


def run_tests(component):
    scope = {
        "asyncio": asyncio, "json": json, "uuid4": uuid4, "Any": Any,
        "Literal": Literal, "NotRequired": NotRequired, "TypedDict": TypedDict,
        "HomeAssistant": object, "TIMELINE_STORAGE_VERSION": 1,
        "TIMELINE_STORAGE_KEY": "isolated.timeline",
    }

    def execute(path, predicate):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        nodes = [node for node in tree.body if predicate(node)]
        module = ast.Module(body=[ast.parse("from __future__ import annotations").body[0], *nodes],
                            type_ignores=[])
        exec(compile(module, str(path), "exec"), scope)

    execute(component / "migrator" / "timeline.py", lambda n:
            isinstance(n, ast.ClassDef))
    execute(component / "migrator" / "ownership.py", lambda n:
            isinstance(n, (ast.Assign, ast.ClassDef, ast.FunctionDef)))
    execute(component / "diagnostics_tests.py", lambda n:
            isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and (n.name in {"DiagnosticFailure", "_require", "_DiagnosticTimelineStore", "_timeline_timestamp"}
                 or n.name.startswith("async_test_timeline_")))

    async def run():
        for name in ("lifecycle", "identity_reuse", "baseline", "intervals", "persistence"):
            result = await scope["async_test_timeline_" + name](None, None, "isolated")
            assert result["isolated"] is True

    asyncio.run(run())
