"""Run CI-only Timeline/Monitoring routines without HA or a database."""

from __future__ import annotations

import ast
from collections import Counter
from copy import deepcopy
import asyncio
import json
import hashlib
import runpy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal, NotRequired, TypedDict
from uuid import uuid4


def run_tests(component):
    enums = runpy.run_path(str(component / "enums.py"))
    persisted = ("handled pending analyzing retry ready migrating completed conflict no_source "
                 "failed superseded approved_merge approved_delete approved_custom_target ignored").split()
    assert sorted(json.loads(json.dumps(list(enums["JournalStatus"])))) == sorted(persisted)
    scope = {
        "Status": enums["JournalStatus"], "Counter": Counter,
        "RepairDecision": enums["RepairDecision"], "WorkerInstruction": enums["WorkerInstruction"],
        "deepcopy": deepcopy, "asyncio": asyncio, "json": json, "hashlib": hashlib, "uuid4": uuid4, "Any": Any, "datetime": datetime,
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
    execute(component.parents[1] / "scripts" / "diagnostic_routines.py", lambda n:
            isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and (n.name in {"DiagnosticFailure", "_require", "_DiagnosticTimelineStore", "_timeline_timestamp"}
                 or n.name.startswith(("async_test_timeline_", "async_test_monitoring_"))))

    # Current-format Journal admission and crash recovery without HA storage.
    execute(component / "const.py", lambda n:
            isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and
            t.id == "JOURNAL_SCHEMA" for t in n.targets))
    execute(component / "migrator" / "journal.py", lambda n:
            (isinstance(n, ast.ClassDef) and n.name == "ProcessingJournal")
            or (isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id in {"_JOURNAL_STATUSES", "_ACTIVE_STATUSES", "_MERGE_DISABLED"} for x in n.targets)))

    execute(component / "migrator" / "eventor.py", lambda node: isinstance(node, ast.ClassDef))
    Eventor = scope["Eventor"]

    # Exercise the production Ledger audit filtering and write-plan admission
    # without any database or Home Assistant runtime.
    model = runpy.run_path(str(component / "migrator" / "segment_model.py"))
    scope.update({name: model[name] for name in ("latest_segment_snapshots", "snapshot_from_entry", "segment_record_id")})
    execute(component / "migrator" / "ledger.py", lambda n:
            isinstance(n, ast.FunctionDef) and n.name in {"latest_segment_states", "physical_segment_states", "physical_ledger_scopes"})
    execute(component / "worker.py", lambda n:
            isinstance(n, ast.ClassDef) and n.name == "WriteVerificationError"
            or isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_build_write_plan")

    execute(component / "migrator" / "manager.py", lambda n:
            isinstance(n, ast.ClassDef) and n.name == "MigratorManager")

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
        journal.diagnostic_delays = None
        journal._entries = []
        journal._deletion_requests = []
        journal._gap_checks = {}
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
                                "deletion_requests": [], "gap_checks": {}})
        await journal.async_load()
        t0, t1, t2, t3 = ("2026-01-01T00:00:00+00:00", "2026-01-01T01:00:00+00:00",
                          "2026-01-01T02:00:00+00:00", "2026-01-01T03:00:00+00:00")
        candidates = [{"entity_id": alias, "start": t1, "stop": t2} for alias in ("counter.a", "counter.b")]
        checks = scope["monitoring_gap_checks"]("owner", candidates, [(t0, t1), (t2, t3)])
        assert len(checks) == 2 and checks[0]["gap_id"] == checks[1]["gap_id"]
        assert checks[0]["scope_id"] != checks[1]["scope_id"]
        assert checks == scope["monitoring_gap_checks"]("owner", candidates, [(t0, t1), (t2, t3)])
        assert all(check["status"] == "unchecked" and check["scope"]["record_count"] is None for check in checks)
        journal._gap_checks = {check["scope_id"]: check for check in checks}
        await journal._async_save_locked()
        journal._gap_checks = {}
        await journal.async_load()
        assert list(journal.gap_checks()) == checks and journal.has_processing_state()
        journal._gap_checks = {}
        timeline = SimpleNamespace(
            current_rename_revision=lambda registry: registry,
            entries=lambda: (),
        )
        for operation, status, claim, source, target in (
            ("ready", "ready", "ready", 10, 0),
            ("delete", "approved_delete", "delete", 0, 2),
            ("custom_target", "approved_custom_target", "custom_target", 0, 2),
        ):
            row = {"registry_entry_id": operation, "timeline_event_id": operation,
                   "rename_timestamp": "2026-01-01T01:00:00+00:00", "status": status,
                   "source_records": source, "unknown_target_records": target,
                   "new_entity_id": "counter.new", "old_entity_id": "counter.old",
                   "attempts": 1, "last_error": None,
                   "merge_allowed": True, "custom_target_entity_id": "counter.archive",
                   "analysis_windows": [{"start": t1, "stop": t2,
                                         "unknown_target_records": target, "target_units": ["V", "mV"]}]}
            journal._entries = [row]
            claimed = await getattr(journal, f"async_claim_{claim}_for_write")(timeline)
            assert claimed["status"] == "migrating" and claimed["write_operation"] == operation
            assert claimed["write_attempts"] == 1 and claimed["write_expected_records"] == source
            if operation in {"delete", "custom_target"}:
                assert claimed["write_expected_target_records"] == target
            assert claimed["operation_id"] and claimed["operation_id"] != operation
            if operation in {"delete", "custom_target"}:
                assert claimed["analysis_windows"][0]["target_segment_id"]
            assert await getattr(journal, f"async_claim_{claim}_for_write")(timeline) is None
            # Read the original plain-string format after a JSON round trip.
            assert type(claimed["write_operation"]) is str
            await store.async_save(json.loads(json.dumps(await store.async_load())))
            await journal.async_load()
            assert journal._entries[0]["analysis_windows"] == claimed["analysis_windows"]
            # A normal restart must restore the operation, not discard its approval.
            timeline.entries = lambda: ({"id": operation, "event_type": "rename",
                                         "registry_entry_id": operation, "entity_id": "counter.new",
                                         "previous_entity_id": "counter.old",
                                         "event_timestamp": row["rename_timestamp"]},)
            await journal.async_reconcile(timeline)
            assert journal._entries[0]["status"] == status
            assert journal._entries[0]["write_attempts"] == 1
            again = await getattr(journal, f"async_claim_{claim}_for_write")(timeline)
            assert again["operation_id"] == claimed["operation_id"]

        assert await journal.async_claim_merge_for_write(timeline) is None
        before = journal.entries()
        for instruction in ("bogus", enums["WorkerInstruction"].DELETE_HISTORY,
                            enums["WorkerInstruction"].DELETE_CONFLICT_AND_MIGRATE):
            try:
                await journal._async_claim_write(timeline, "ready", instruction)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid or mismatched migration instruction accepted")
        assert journal.entries() == before

        # Unknown interrupted instructions remain failed, not reinterpreted.
        bad = {**journal._entries[0], "status": "migrating", "write_operation": "bogus"}
        journal._entries = [bad]
        await journal.async_reconcile(timeline)
        assert journal._entries[0]["status"] == "failed"
        assert journal._entries[0]["operation_id"] == bad["operation_id"]

        # Reopen independent stores after faults at either registration boundary.
        tl_store = scope["_DiagnosticTimelineStore"]()
        jr_store = scope["_DiagnosticTimelineStore"]()

        async def reopen():
            timeline = scope["EntityTimeline"](None, store=tl_store)
            state = Journal.__new__(Journal)
            state._lock = asyncio.Lock()
            state._store = jr_store
            state._entries, state._deletion_requests, state._gap_checks = [], [], {}
            await timeline.async_load()
            await state.async_load()
            return Eventor(timeline, state)

        service = await reopen()
        assert await service.async_is_empty()
        for failing in (tl_store, jr_store):
            failing.fail = True
            try:
                await service.async_record_creation("fault", "counter.fault", t0)
            except OSError:
                pass
            else:
                raise AssertionError("Registration failure was hidden")
            failing.fail = False
            assert not (await service.async_get_entity_requests("fault")) and not jr_store.saves
            assert (await service.async_get_counts())["timeline_events"] == int(failing is jr_store)
            assert service.healthy == (failing is tl_store)
            service = await reopen()
        await service.async_reconcile()
        fact = service.latest_event("fault")
        assert [row["timeline_event_id"] for row in (await service.async_get_entity_requests("fault"))] == [fact["id"]]
        await service.async_record_rename("fault", "counter.fault", "counter.next", t1, boundary_estimated=True)
        assert service.current_entries()[0]["status"] == "pending"
        assert service.summary()["queued"] == 1
        await service.async_record_delete("fault", "counter.next", t2, boundary_estimated=True)
        restore = await service.async_record_restore("fault", "counter.next", t3, boundary_estimated=True)
        assert restore["event_type"] == "restore" and restore["boundary_estimated"]
        assert not service.current_entries() and len((await service.async_get_entity_requests("fault"))) == 4
        service = await reopen()
        await service.async_reconcile()
        assert [r["timeline_event_id"] for r in (await service.async_get_entity_requests("fault"))] == [
            event["id"] for event in service.lifecycle_events_through("fault", restore["id"])]
        saves = jr_store.saves
        await service.async_reconcile()
        assert jr_store.saves == saves
        print("PASS  Eventor registration faults, clean reload, estimated events and idempotent recovery")

        # Exercise the real Timeline and Journal through registration, recovery
        # and a same-alias Restore. Baselines never generate processing requests.
        journal._entries = []
        facts = scope["EntityTimeline"](None, store=scope["_DiagnosticTimelineStore"]())
        eventor = Eventor(facts, journal)
        await eventor.async_record_baselines((("baseline", "counter.baseline"),), t0)
        assert not (await eventor.async_get_counts())["journal_revisions"]
        created = await eventor.async_record_creation("owner", "counter.old", t0)
        rename = await eventor.async_record_rename("owner", "counter.old", "counter.new", t1)
        deleted = await eventor.async_record_delete("owner", "counter.new", t2)
        restored = await eventor.async_record_creation("owner", "counter.new", t3)
        events = (created, rename, deleted, restored)
        assert [row["timeline_event_id"] for row in (await eventor.async_get_entity_requests("owner"))] == [e["id"] for e in events]
        assert await eventor.async_record_creation("owner", "counter.new", t3) is None
        for event in events:
            expected = {"timeline_event_id": event["id"], "status": "pending",
                        "module": "migrator", "attempts": 0, "last_error": None}
            assert await journal.async_register_event(event) == expected
            saves = store.saves
            assert await journal.async_register_event(event) == expected and store.saves == saves
        assert [r["timeline_event_id"] for r in journal.entries()] == [e["id"] for e in events]
        assert all(r["status"] == "pending" for r in journal.entries())
        assert facts.current_rename_revision("owner") is None
        assert not await eventor.async_is_empty()
        assert await eventor.async_get_counts() == {
            "timeline_events": 5, "journal_revisions": 4, "monitoring_events": 0}
        assert not await eventor.async_get_entity_requests("baseline")
        assert await eventor.async_get_request("unknown") is None
        assert await eventor.async_get_event_ids({"create", "restore"}) == {created["id"], restored["id"]}
        assert (await eventor.async_get_latest_events())["owner"] == restored
        active = await eventor.async_get_active_requests()
        assert tuple(item["event"] for item in active) == events
        assert tuple(item["job"] for item in active) == journal.entries()
        active[0]["job"]["status"] = "failed"
        active[0]["event"]["entity_id"] = "counter.modified"
        assert eventor.event_by_id(created["id"]) == created
        assert (await eventor.async_get_request(created["id"]))["status"] == "pending"
        assert eventor.has_pending_lifecycle()
        from unittest.mock import AsyncMock
        manager = scope["MigratorManager"].__new__(scope["MigratorManager"])
        manager._eventor = eventor
        manager._async_process_delete = AsyncMock()
        manager._async_resolve_restoration = AsyncMock()
        manager._async_process_analysis = AsyncMock()
        for event in (created, deleted, restored):
            claim = await eventor.async_claim_next(3600)
            assert claim["timeline_event_id"] == event["id"]
            await manager._async_process_request(claim)
        manager._async_process_delete.assert_awaited_once_with(deleted)
        manager._async_resolve_restoration.assert_awaited_once()
        assert manager._async_resolve_restoration.await_args.args[0]["id"] == deleted["id"]
        manager._async_process_analysis.assert_not_awaited()
        assert not journal._deletion_requests
        assert not eventor.has_pending_lifecycle()
        await journal.async_mark_failed(deleted["id"], "metadata unavailable")
        await journal.async_mark_handled({deleted["id"]})
        assert journal.entries()[2]["status"] == "failed"
        await journal.async_mark_handled({deleted["id"]}, startup=True)
        assert [r["status"] for r in journal.entries()] == ["handled", "superseded", "handled", "handled"]
        assert await eventor.async_claim_next(0) is None
        assert not await eventor.async_get_active_requests()
        assert await eventor.async_get_entity_requests("owner") == journal.entries()
        # Completed write evidence remains available without unrelated owners.
        mixed = Journal.__new__(Journal)
        completed = {**journal.entries()[1], **journal._rename_context(rename),
                     "status": "completed", "write_attempts": 1, "operation_id": "op",
                     "analysis_windows": [{"source": "counter.old"}]}
        unrelated = {**created, "id": "other", "registry_entry_id": "other-owner"}
        mixed._entries = [journal._new_entry(unrelated), completed]
        timeline_view = scope["EntityTimeline"](None, store=tl_store)
        timeline_view._set_events([*events, unrelated])
        view = Eventor(timeline_view, mixed)
        history = await view.async_get_entity_requests("owner")
        assert history == (completed,)
        history[0]["analysis_windows"][0]["source"] = "modified"
        assert (await view.async_get_request(rename["id"]))["analysis_windows"][0]["source"] == "counter.old"
        assert [r["event"]["id"] for r in await view.async_get_active_requests()] == ["other"]
        print("PASS  Eventor A2 targeted queries, joined active requests, isolation and retained history")
        # Simulate the missing second write by losing one row at a time.
        original = journal.entries()
        for missing in events:
            await journal._async_save_locked(entries=[
                r for r in original if r["timeline_event_id"] != missing["id"]])
            await journal.async_load()
            await eventor.async_reconcile()
            assert [r["timeline_event_id"] for r in journal.entries()] == [e["id"] for e in events]
            assert all(r == original[i] for i, r in enumerate(journal.entries())
                       if r["timeline_event_id"] != missing["id"])
            assert journal.entries()[events.index(missing)]["status"] == (
                "superseded" if missing is rename else "pending")
            saves = store.saves
            await eventor.async_reconcile()
            assert store.saves == saves
        # Recover an interrupted lifecycle claim and never re-admit a stale write.
        assert (await eventor.async_claim_next(0))["timeline_event_id"] == restored["id"]
        await journal.async_load()
        await eventor.async_reconcile()
        assert journal.entries()[-1]["status"] == "pending"
        await journal.async_mark_handled({restored["id"]})
        journal._entries[1] = {**original[1], **journal._rename_context(rename),
                               "status": "ready", "source_records": 10}
        assert await journal.async_claim_ready_for_write(facts) is None
        await eventor.async_reconcile()
        assert journal.entries()[1]["status"] == "superseded"
        # Current Rename recovery must restore a missing row, respect delay,
        # and derive the write context only on claim.
        latest = await facts.async_append_rename("owner", "counter.new", "counter.last",
                                                datetime.now(UTC).isoformat())
        await eventor.async_reconcile()
        assert await eventor.async_claim_next(3600) is None
        # Repeated sensor reads must reuse counts without exposing mutable state.
        current, history = eventor.status_counts()
        assert current == {"pending": 1}
        assert history == Counter(row["status"] for row in journal.entries())
        current.clear()
        history.clear()
        cached = eventor._counts
        assert eventor.status_counts()[0] == {"pending": 1} and eventor._counts is cached
        claim = await eventor.async_claim_next(0)
        assert eventor.status_counts()[0] == {"analyzing": 1}
        assert claim["timeline_event_id"] == latest["id"] and claim["new_entity_id"] == "counter.last"
        await manager._async_process_request(claim)
        manager._async_process_analysis.assert_awaited_once_with(claim)
        await journal.async_load()
        await eventor.async_reconcile()
        assert journal.entries()[-1]["status"] == "pending"
        assert eventor.status_counts()[0] == {"pending": 1}
        snapshot = facts.grouped()
        snapshot["owner"][-1]["event_type"] = "delete"
        assert facts.current_rename_revision("owner") == latest["id"]
        await facts.async_append_delete("owner", "counter.last", datetime.now(UTC).isoformat())
        assert not eventor.status_counts()[0]  # Timeline changed before registration.
        assert eventor.status_counts()[1] == Counter(r["status"] for r in journal.entries())
        print("PASS  Stored status values, detached counts and Journal/Timeline invalidation")
        print("PASS  Four-event registration, deduplication, delayed claim and restart recovery")

        # Registration is append-only. Processing supersedes stale work.
        old = {"timeline_event_id": "old", "registry_entry_id": "owner",
               "status": "ready", "next_retry_at": None}
        event = {"id": "new", "registry_entry_id": "owner", "event_type": "rename",
                 "event_timestamp": t3, "previous_entity_id": "counter.old",
                 "entity_id": "counter.new"}
        journal._entries = [old]
        await journal.async_register_event(event)
        assert journal._entries[0]["status"] == "ready"
        timeline.current_rename_revision = lambda _: "new"
        timeline.event_by_id = lambda key: {**event, "id": key}
        assert await journal.async_claim_next(0, timeline)
        assert old["status"] == "ready"
        assert journal._entries[0]["status"] == "superseded"
        await journal.async_mark_failed("old", "stale analysis")
        assert journal._entries[0]["status"] == "superseded"

        # Staged state is invisible during a save and is published only on success.
        entered, release = asyncio.Event(), asyncio.Event()
        async def blocked_save(data):
            entered.set()
            await release.wait()
            await store.async_save(data)
        journal._store = SimpleNamespace(async_save=blocked_save)
        claim = asyncio.create_task(journal.async_mark_failed("new", "test failure"))
        await entered.wait()
        assert journal._entries[1]["status"] == "analyzing"
        claim.cancel()
        await asyncio.sleep(0)
        assert journal._lock.locked()
        claim.cancel()
        release.set()
        try:
            await claim
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Cancellation not propagated")
        assert journal._entries[1]["status"] == "failed"
        assert not journal._lock.locked() and journal.healthy
        assert (await store.async_load())["entries"][1]["status"] == "failed"

        async def failed_save(data):
            raise OSError("intentional write failure")
        journal._store = SimpleNamespace(async_save=failed_save)
        before = journal.entries()
        try:
            await journal.async_register_event({**event, "id": "another"})
        except OSError:
            pass
        else:
            raise AssertionError("Journal accepted failed save")
        assert journal.entries() == before and not journal.healthy
        journal._store = store
        try:
            await journal.async_mark_failed("new", "must remain blocked")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Journal admitted new changes after failed save")
        assert journal.entries() == before

        # Analysis is validated before publishing even when no storage error occurs.
        journal = Journal.__new__(Journal)
        journal._lock = asyncio.Lock()
        journal.diagnostic_delays = None
        journal._entries = [{**old, "status": "analyzing"}]
        journal._gap_checks = {}
        journal._deletion_requests = []
        journal._store = store
        result = {
            "duration_seconds": 0.1, "windows": [], "ready_windows": 0,
            "no_source_windows": 0, "conflict_windows": 0, "source_records": 0,
            "unknown_target_records": 0, "source_measurements": 0,
            "unknown_target_measurements": 0, "current_unit": None,
            "current_unit_known": True, "source_units": [], "target_units": [],
            "unknown_intervals": [], "gap_checks": [{"registry_entry_id": "wrong"}],
        }
        try:
            await journal.async_finish("old", status="no_source", analyzed_at=t3, result=result)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid gap was admitted")
        assert journal._entries[0]["status"] == "analyzing"
        result["gap_checks"] = []
        assert await journal.async_finish("old", status="no_source", analyzed_at=t3, result=result)
        assert journal._entries[0]["status"] == "no_source"
        print("PASS  Journal snapshot publication, cancellation, save failure, stale status and analysis handoff")
        known = {"entity_id": "counter.old", "start": "2026-01-01T01:00:00+00:00",
                 "stop": "2026-01-01T02:00:00+00:00", "baseline": False}
        plan = {"entity_id": "counter.physical", "logical_entity_id": "counter.old",
                "start": known["start"], "stop": known["stop"],
                "source_records": 10, "unknown_target_records": 0,
                "segment_id": str(uuid4()), "segment_revision": 1, "target_segment_id": None}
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
        # Without a monitoring session, a closed interval is Unknown, never Known.
        _, intervals, unknown = scope["derive_interval_coverage"]([
            {"event_type": "baseline", "entity_id": "counter.old", "event_timestamp": known["start"]},
            {"event_type": "rename", "previous_entity_id": "counter.old", "entity_id": "counter.new", "event_timestamp": known["stop"]},
        ])
        assert len(intervals) == 1 and intervals[0]["stop"] is None and len(unknown) == 1
        # Resolve all segment revisions before filtering by the current alias.
        def evidence(owner, start, stop, alias, created, sid=None, revision=1, state="normal", logical=None):
            sid = sid or str(uuid4())
            return {"registry_entry_id": owner, "start": start, "stop": stop,
                    "physical_entity_id": alias, "logical_entity_id": logical or alias,
                    "created_at": created, "record_type": "segment", "marker": "",
                    "record_id": scope["segment_record_id"](sid, revision),
                    "segment_id": sid, "segment_revision": revision, "segment_state": state,
                    "record_count": 0 if state == "deleted" else 5,
                    "operation_id": str(uuid4()), "timeline_event_id": "event"}
        alias = "counter.reused"
        a = evidence("a", t0, t1, alias, t1)
        b = evidence("b", t1, t2, alias, t2)
        c = evidence("c", t2, t3, alias, t2)
        moved = evidence("c", t2, t3, "counter.moved", t3, c["segment_id"], 2, logical=alias)
        removed = evidence("d", t2, t3, alias, t3, state="deleted")
        histories = {a["segment_id"]: [a], b["segment_id"]: [b],
                     c["segment_id"]: [c, moved], removed["segment_id"]: [removed]}
        backend = SimpleNamespace(
            list_ledger_entries_by_physical=lambda _: [a, b, c, removed],
            list_ledger_entries_by_segment=lambda sid: histories[sid],
            list_ledger_entries_by_segments=lambda ids: [row for sid in ids for row in histories[sid]],
        )
        lookup = scope["physical_ledger_scopes"]
        found = lookup(backend, alias, "a")
        assert [(item["classification"], item["owner_registry_entry_id"]) for item in found] == [
            ("known", "a"), ("foreign", "b")]
        assert all(item["record_count"] is None for item in found)
        histories[b["segment_id"]] = [evidence("b", t0, t2, alias, t2, b["segment_id"])]
        found = lookup(backend, alias, "a")
        assert all(item["classification"] == "unknown" and item["owner_registry_entry_id"] is None
                   for item in found)

    asyncio.run(run())
