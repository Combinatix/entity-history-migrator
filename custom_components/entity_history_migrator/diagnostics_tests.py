"""Explicit, non-destructive runtime diagnostics for synchronization and lifecycle tracking."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from threading import Event as ThreadEvent
from time import monotonic
from uuid import uuid4

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .helpers import async_history_operation, async_run_write
from .trace import TraceLog
from .migrator.timeline import EntityTimeline
from .migrator.ownership import derive_ownership_intervals, derive_interval_coverage
from .migrator.monitoring import MonitoringCoverage

SERVICE_RUN_TEST = "run_test"
TEST_NAMES = (
    "lock_contention", "lock_cancellation", "lock_holder_cancellation",
    "lock_exception", "lock_stress", "executor_cancellation",
    "timeline_lifecycle", "timeline_identity_reuse", "timeline_baseline",
    "timeline_intervals", "timeline_persistence",
    "monitoring_lifecycle", "monitoring_recovery", "monitoring_gaps", "monitoring_persistence",
)


def _whole_number(value):
    """HA number selectors may submit integral floats."""
    if type(value) not in (int, float) or not float(value).is_integer():
        raise vol.Invalid("Expected a whole number")
    return int(value)


RUN_TEST_SCHEMA = vol.Schema({
    vol.Required("test"): vol.In(("all", *TEST_NAMES)),
    vol.Optional("hold_seconds", default=10): vol.All(_whole_number, vol.Range(min=1, max=10)),
    vol.Optional("concurrent_tasks", default=2): vol.All(_whole_number, vol.Range(min=2, max=5)),
})


async def async_test_lock_contention(
    hass: HomeAssistant, trace: TraceLog, hold_seconds: int, concurrent_tasks: int
) -> ServiceResponse:
    """Exercise the production lock without any history or storage mutation."""
    run_id = uuid4().hex[:12]
    prefix = f"TEST lock_contention run={run_id}"
    started = monotonic()
    holder_entered = asyncio.Event()
    attempting = [asyncio.Event() for _ in range(concurrent_tasks - 1)]
    requested: dict[int, float] = {}
    entered: dict[int, float] = {}
    left: dict[int, float] = {}
    active = peak_active = 0

    async def participant(index: int) -> None:
        nonlocal active, peak_active
        if index:
            await holder_entered.wait()
            requested[index] = monotonic()
            attempting[index - 1].set()
        else:
            requested[index] = monotonic()
        async with async_history_operation(
            hass, trace, f"source=Diagnostics action=lock_contention run={run_id} task={index}",
            verbose=True,
        ):
            entered[index] = monotonic()
            active += 1
            peak_active = max(peak_active, active)
            try:
                if index == 0:
                    holder_entered.set()
                    for event in attempting:
                        await event.wait()
                    await asyncio.sleep(hold_seconds)
                else:
                    await asyncio.sleep(0)
            finally:
                left[index] = monotonic()
                active -= 1

    await trace.async_write(
        f"{prefix} START tasks={concurrent_tasks} hold_seconds={hold_seconds}"
    )
    reason = ""
    try:
        # A TaskGroup cancels and drains every participant on timeout or unload.
        async with asyncio.timeout(30):
            async with asyncio.TaskGroup() as group:
                for index in range(concurrent_tasks):
                    group.create_task(participant(index))
    except asyncio.CancelledError:
        await trace.async_write(f"{prefix} CANCELLED")
        raise
    except TimeoutError:
        reason = "timeout"
    except Exception as err:
        reason = type(err).__name__

    waits = {
        str(index): round(entered[index] - requested[index], 3)
        for index in range(1, concurrent_tasks) if index in entered
    }
    if not reason:
        if len(left) != concurrent_tasks or active != 0:
            reason = "incomplete"
        elif peak_active != 1:
            reason = "overlapping_critical_sections"
        elif any(
            not (requested[index] < left[0] <= entered[index])
            for index in range(1, concurrent_tasks)
        ):
            reason = "contender_did_not_wait_for_holder"
        else:
            ordered = sorted(entered, key=entered.get)
            if any(left[a] > entered[b] for a, b in zip(ordered, ordered[1:])):
                reason = "overlapping_intervals"

    result = {
        "test": "lock_contention",
        "run_id": run_id,
        "result": "FAIL" if reason else "PASS",
        "tasks": concurrent_tasks,
        "completed_tasks": len(left),
        "peak_active": peak_active,
        "hold_seconds": hold_seconds,
        "wait_seconds": waits,
        "elapsed_seconds": round(monotonic() - started, 3),
    }
    if reason:
        result["reason"] = reason
    await trace.async_write(
        f"{prefix} {result['result']} tasks={len(left)}/{concurrent_tasks} "
        f"peak_active={peak_active} wait_seconds={waits} "
        f"elapsed={result['elapsed_seconds']}s reason={reason or '-'}"
    )
    return result


class DiagnosticFailure(Exception):
    """A test assertion failed, rather than a diagnostic infrastructure error."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise DiagnosticFailure(reason)


class _WaitTrace:
    """Observe the real helper's WAIT notification before a contender queues."""

    def __init__(self, trace: TraceLog, waiting: asyncio.Event) -> None:
        self.trace = trace
        self.waiting = waiting

    async def async_write(self, message: str) -> None:
        await self.trace.async_write(message)
        if message.startswith("LOCK WAIT"):
            self.waiting.set()

    def log_failure(self) -> None:
        self.trace.log_failure()


async def _cancel_task(task: asyncio.Task) -> None:
    task.cancel()
    outcome = (await asyncio.gather(task, return_exceptions=True))[0]
    _require(isinstance(outcome, asyncio.CancelledError), "cancellation_not_propagated")


async def _probe(hass, trace, label: str) -> None:
    """A fresh caller must be able to enter after the tested operation."""
    async with async_history_operation(hass, trace, f"{label} task=probe", verbose=True):
        pass


async def async_test_lock_cancellation(hass, trace, label: str) -> dict:
    waiting = asyncio.Event()
    entered = False

    async def contender():
        nonlocal entered
        async with async_history_operation(
            hass, _WaitTrace(trace, waiting), f"{label} task=waiter", verbose=True
        ):
            entered = True

    async with asyncio.TaskGroup() as group:
        async with async_history_operation(hass, trace, f"{label} task=holder", verbose=True):
            task = group.create_task(contender())
            await waiting.wait()
            await _cancel_task(task)
            _require(not entered, "cancelled_waiter_entered")
    await _probe(hass, trace, label)
    return {"waiter_cancelled": True, "waiter_entered": entered, "probe_entered": True}


async def async_test_lock_holder_cancellation(hass, trace, label: str) -> dict:
    entered = asyncio.Event()
    waiting = asyncio.Event()
    holder_left = False
    follower_entered = False

    async def holder():
        nonlocal holder_left
        async with async_history_operation(hass, trace, f"{label} task=holder", verbose=True):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                holder_left = True

    async def follower():
        nonlocal follower_entered
        async with async_history_operation(
            hass, _WaitTrace(trace, waiting), f"{label} task=follower", verbose=True
        ):
            follower_entered = True

    async with asyncio.TaskGroup() as group:
        owner = group.create_task(holder())
        await entered.wait()
        other = group.create_task(follower())
        await waiting.wait()
        _require(not follower_entered, "follower_entered_before_cancellation")
        await _cancel_task(owner)
        await other
    _require(holder_left and follower_entered, "holder_cleanup_or_follower_missing")
    await _probe(hass, trace, label)
    return {"holder_cancelled": True, "holder_cleanup": holder_left, "follower_entered": follower_entered}


async def async_test_lock_exception(hass, trace, label: str) -> dict:
    class ExpectedError(Exception):
        pass

    caught = False
    try:
        async with async_history_operation(hass, trace, f"{label} task=holder", verbose=True):
            raise ExpectedError("intentional diagnostic exception")
    except ExpectedError:
        caught = True
    _require(caught, "exception_not_propagated")
    await _probe(hass, trace, label)
    return {"exception_propagated": caught, "probe_entered": True}


async def async_test_lock_stress(hass, trace, label: str) -> dict:
    # Keep the stress run quiet: check the real helper's critical sections in
    # memory rather than adding hundreds of diagnostic trace lines.
    active = peak = completed = 0
    tasks, iterations = 20, 10

    async def participant(index: int):
        nonlocal active, peak, completed
        for iteration in range(iterations):
            async with async_history_operation(
                hass, None, f"{label} task={index} iteration={iteration}"
            ):
                active += 1
                peak = max(peak, active)
                try:
                    await asyncio.sleep(0)
                    completed += 1
                finally:
                    active -= 1

    async with asyncio.TaskGroup() as group:
        for index in range(tasks):
            group.create_task(participant(index))
    _require(peak == 1 and active == 0, "overlapping_critical_sections")
    _require(completed == tasks * iterations, "incomplete_stress_operations")
    await _probe(hass, trace, label)
    return {"tasks": tasks, "operations": completed, "peak_active": peak}


async def async_test_executor_cancellation(hass, trace, label: str) -> dict:
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    waiting = asyncio.Event()
    release = ThreadEvent()
    exited = ThreadEvent()
    timed_out = ThreadEvent()
    follower_entered = False
    follower_after_exit = False

    def blocking_work():
        try:
            loop.call_soon_threadsafe(started.set)
            if not release.wait(5):
                timed_out.set()
        finally:
            exited.set()

    async def holder():
        async with async_history_operation(hass, trace, f"{label} task=executor", verbose=True):
            await async_run_write(hass, blocking_work)

    async def follower():
        nonlocal follower_entered, follower_after_exit
        async with async_history_operation(
            hass, _WaitTrace(trace, waiting), f"{label} task=follower", verbose=True
        ):
            follower_entered = True
            follower_after_exit = exited.is_set()

    async with asyncio.TaskGroup() as group:
        owner = group.create_task(holder())
        try:
            await started.wait()
            other = group.create_task(follower())
            await waiting.wait()
            owner.cancel()
            await asyncio.sleep(0)
            owner.cancel()
            await asyncio.sleep(0)
            _require(not owner.done(), "executor_owner_finished_early")
            _require(not follower_entered and not exited.is_set(), "executor_lock_released_early")
        finally:
            # Even on failure, timeout, or unload the test thread can exit.
            release.set()
        outcome = (await asyncio.gather(owner, return_exceptions=True))[0]
        _require(isinstance(outcome, asyncio.CancelledError), "cancellation_not_propagated")
        await other
    _require(exited.is_set() and not timed_out.is_set(), "executor_did_not_finish_normally")
    _require(follower_after_exit, "follower_entered_before_executor_exit")
    await _probe(hass, trace, label)
    return {"cancellation_requests": 2, "executor_finished": True, "follower_after_executor": True}


class _DiagnosticTimelineStore:
    """Isolated JSON round-trip store: never touches Home Assistant storage."""

    def __init__(self):
        self.payload = None
        self.saves = 0
        self.fail = False

    async def async_load(self):
        return json.loads(self.payload) if self.payload is not None else None

    async def async_save(self, events):
        if self.fail:
            raise OSError("synthetic_store_failure")
        self.payload = json.dumps(events)
        self.saves += 1


def _timeline_timestamp(hour: int) -> str:
    return f"2026-01-01T{hour:02d}:00:00+00:00"


async def async_test_timeline_lifecycle(hass, trace, label: str) -> dict:
    store = _DiagnosticTimelineStore()
    timeline = EntityTimeline(hass, store=store)
    ts = _timeline_timestamp
    created = await timeline.async_record_creation("a", "counter.aaa", ts(1))
    _require(created is not None and created["event_type"] == "create", "create_missing")
    _require(await timeline.async_record_creation("a", "counter.aaa", ts(1)) is None,
             "duplicate_create")
    rename = await timeline.async_append_rename("a", "counter.aaa", "counter.bbb", ts(2))
    duplicate = await timeline.async_append_rename("a", "counter.aaa", "counter.bbb", ts(2))
    _require(duplicate["id"] == rename["id"], "duplicate_rename")
    deletion = await timeline.async_append_delete("a", "counter.bbb", ts(3))
    restore = await timeline.async_record_creation("a", "counter.bbb_2", ts(4))
    _require(restore is not None and restore["event_type"] == "restore", "restore_missing")
    _require(timeline.restoration_for_deletion(deletion) == restore, "restore_pair_mismatch")
    _require(await timeline.async_record_creation("a", "counter.bbb_2", ts(4)) is None,
             "duplicate_restore")
    _require([e["event_type"] for e in timeline.entries()] == ["create", "rename", "delete", "restore"],
             "lifecycle_order")
    _require(timeline.latest_rename_revision("a") == rename["id"], "journal_revision_changed")
    _require(timeline.current_alias_start("a", "counter.bbb_2", ts(0)) == ts(4), "restore_boundary")
    return {"events": len(timeline.entries()), "isolated": True}


async def async_test_timeline_identity_reuse(hass, trace, label: str) -> dict:
    timeline = EntityTimeline(hass, store=_DiagnosticTimelineStore())
    ts = _timeline_timestamp
    await timeline.async_monitoring_start("session", ts(1))
    await timeline.async_record_creation("a", "counter.aaa", ts(1))
    await timeline.async_append_delete("a", "counter.aaa", ts(2))
    await timeline.async_record_creation("b", "counter.aaa", ts(3))
    await timeline.async_record_creation("a", "counter.aaa_2", ts(4))
    groups = timeline.grouped()
    alias_a, intervals_a = derive_ownership_intervals(timeline.lifecycle_events_through("a", groups["a"][-1]["id"]))
    alias_b, intervals_b = derive_ownership_intervals(timeline.lifecycle_events_through("b", groups["b"][-1]["id"]))
    _require(alias_a == "counter.aaa_2" and alias_b == "counter.aaa", "identity_alias_mismatch")
    _require(intervals_a[0]["stop"] == ts(2) and intervals_b[0]["start"] == ts(3),
             "alias_reuse_boundary")
    _require(intervals_a[1]["start"] == ts(4), "restored_gap_claimed")
    _require(len(intervals_a) == 2 and len(intervals_b) == 1, "identity_intervals_mixed")
    return {"identities": len(groups), "isolated": True}


async def async_test_timeline_baseline(hass, trace, label: str) -> dict:
    store = _DiagnosticTimelineStore()
    timeline = EntityTimeline(hass, store=store)
    ts = _timeline_timestamp
    await timeline.async_record_creation("known", "counter.known", ts(1))
    before = timeline.entries()
    identities = (("known", "counter.known"), ("a", "counter.aaa"), ("b", "counter.bbb"),
                  ("a", "counter.aaa"))
    _require(await timeline.async_append_baselines(identities, ts(2)) == 2, "baseline_count")
    _require(store.saves == 2, "baseline_not_batched")
    _require(await timeline.async_append_baselines(identities, ts(3)) == 0, "duplicate_baseline")
    _require(store.saves == 2 and timeline.entries()[:1] == before, "existing_facts_changed")
    _require(timeline.rename_grouped() == {}, "baseline_created_rename_job")
    _, intervals = derive_ownership_intervals(timeline.grouped()["a"])
    _require(intervals[0]["start"] == ts(2) and intervals[0]["stop"] is None,
             "baseline_claimed_earlier_history")
    return {"baselines": 2, "batch_saves": 1, "isolated": True}


async def async_test_timeline_intervals(hass, trace, label: str) -> dict:
    timeline = EntityTimeline(hass, store=_DiagnosticTimelineStore())
    ts = _timeline_timestamp
    await timeline.async_append_baselines((("a", "counter.aaa"),), ts(1))
    await timeline.async_monitoring_start("first", ts(1))
    await timeline.async_append_rename("a", "counter.aaa", "counter.bbb", ts(2))
    await timeline.async_monitoring_stop("first", ts(2), recovered=False)
    await timeline.async_append_rename("a", "counter.bbb", "counter.ccc", ts(3),
                                      boundary_estimated=True)
    await timeline.async_monitoring_start("second", ts(3))
    await timeline.async_append_delete("a", "counter.ccc", ts(4))
    await timeline.async_monitoring_stop("second", ts(4), recovered=False)
    await timeline.async_append_restore("a", "counter.ddd", ts(5), boundary_estimated=True)
    estimated = await timeline.async_append_delete("a", "counter.ddd", ts(6), boundary_estimated=True)
    alias, intervals = derive_ownership_intervals(timeline.lifecycle_events_through("a", estimated["id"]))
    _require(alias is None and len(intervals) == 2, "uncertain_intervals_claimed")
    _require([(i["entity_id"], i["start"], i["stop"]) for i in intervals] == [
        ("counter.aaa", ts(1), ts(2)), ("counter.ccc", ts(3), ts(4)),
    ], "interval_bounds")
    _require(estimated["boundary_estimated"] and "ownership_start" not in estimated, "estimated_delete_scope")
    return {"proven_closed_intervals": len(intervals), "isolated": True}


async def async_test_timeline_persistence(hass, trace, label: str) -> dict:
    store = _DiagnosticTimelineStore()
    ts = _timeline_timestamp
    # Reject old storage without rewriting it, then exercise the new format.
    legacy_rows = [{"id": "legacy", "registry_entry_id": "old",
                    "rename_timestamp": ts(2), "old_entity_id": "counter.old",
                    "new_entity_id": "counter.new", "ownership_start": ts(1)}]
    await store.async_save(legacy_rows)
    timeline = EntityTimeline(hass, store=store)
    try:
        await timeline.async_load()
    except ValueError:
        pass
    else:
        raise DiagnosticFailure("legacy_timeline_accepted")
    _require(await store.async_load() == legacy_rows, "legacy_timeline_modified")
    await store.async_save([])
    await timeline.async_load()
    await timeline.async_append_baselines((("a", "counter.aaa"),), ts(3))
    await timeline.async_record_creation("b", "counter.bbb", ts(4))
    before = timeline.entries()
    reloaded = EntityTimeline(hass, store=store)
    await reloaded.async_load()
    _require(reloaded.entries() == before, "json_roundtrip_mismatch")
    _require(all("ownership_start" not in event for event in before), "redundant_ownership_start")
    _require(await reloaded.async_append_baselines((("a", "counter.aaa"),), ts(5)) == 0,
             "baseline_duplicated_after_reload")
    store.fail = True
    try:
        await reloaded.async_record_creation("failed", "counter.failed", ts(6))
    except OSError:
        pass
    else:
        raise DiagnosticFailure("save_failure_not_propagated")
    _require(reloaded.entries() == before and reloaded.latest_event("failed") is None,
             "unsaved_fact_published")
    _require(await store.async_load() == list(before), "persisted_facts_changed")
    return {"events": len(before), "json_roundtrip": True, "isolated": True}


async def async_test_monitoring_lifecycle(hass, trace, label: str) -> dict:
    timeline_store = _DiagnosticTimelineStore()
    watermark_store = _DiagnosticTimelineStore()
    timeline = EntityTimeline(hass, store=timeline_store)
    monitoring = MonitoringCoverage(hass, timeline, store=watermark_store)
    ts = _timeline_timestamp
    await timeline.async_append_baselines((("a", "counter.aaa"),), ts(1))
    first = await monitoring.async_start(ts(1))
    _require(await monitoring.async_checkpoint(ts(2), pending=False), "heartbeat_missing")
    _require(await monitoring.async_stop(ts(3), clean=True) == ts(3), "clean_stop")
    reloaded = EntityTimeline(hass, store=timeline_store)
    await reloaded.async_load()
    monitoring = MonitoringCoverage(hass, reloaded, store=watermark_store)
    _require(await monitoring.async_recover(ts(4)) is None, "clean_stop_recovered_twice")
    second = await monitoring.async_start(ts(4))
    _require(first != second, "session_id_reused")
    _require(reloaded.monitoring_windows() == [(ts(1), ts(3)), (ts(4), None)],
             "coverage_session_bounds")
    _require(set(reloaded.grouped()) == {"a"} and len(reloaded.entries()) == 1,
             "global_events_leaked_into_entity_timeline")
    _require(reloaded.rename_grouped() == {}, "monitoring_created_rename")
    await monitoring.async_stop(ts(5), clean=True)
    return {"sessions": 2, "monitoring_events": len(reloaded.monitoring_events()), "isolated": True}


async def async_test_monitoring_recovery(hass, trace, label: str) -> dict:
    timeline_store = _DiagnosticTimelineStore()
    watermark_store = _DiagnosticTimelineStore()
    ts = _timeline_timestamp
    timeline = EntityTimeline(hass, store=timeline_store)
    monitoring = MonitoringCoverage(hass, timeline, store=watermark_store)
    session = await monitoring.async_start(ts(1))
    _require(await monitoring.async_checkpoint(ts(2), pending=False), "checkpoint_missing")
    _require(not await monitoring.async_checkpoint(ts(3), pending=True), "pending_advanced_watermark")
    fact = await timeline.async_record_creation("a", "counter.aaa", ts(3))
    _require(fact["monitoring_session_id"] == session, "live_fact_not_tagged")
    reloaded = EntityTimeline(hass, store=timeline_store)
    await reloaded.async_load()
    recovered = MonitoringCoverage(hass, reloaded, store=watermark_store)
    _require(await recovered.async_recover(ts(5)) == ts(3), "durable_fact_watermark_lost")
    _require(reloaded.monitoring_windows() == [(ts(1), ts(3))], "crash_gap_claimed")
    await recovered.async_start(ts(5))
    await watermark_store.async_save({"session_id": session, "last_seen": ts(7), "running": True})
    second = EntityTimeline(hass, store=timeline_store)
    await second.async_load()
    fresh = MonitoringCoverage(hass, second, store=watermark_store)
    _require(await fresh.async_recover(ts(8)) == ts(5), "stale_session_watermark_used")
    _require(second.monitoring_windows() == [(ts(1), ts(3)), (ts(5), ts(5))],
             "missing_watermark_extended_session")
    return {"recovered_sessions": 2, "isolated": True}


async def async_test_monitoring_gaps(hass, trace, label: str) -> dict:
    timeline = EntityTimeline(hass, store=_DiagnosticTimelineStore())
    monitoring = MonitoringCoverage(hass, timeline, store=_DiagnosticTimelineStore())
    ts = _timeline_timestamp
    await monitoring.async_start(ts(1))
    await timeline.async_record_creation("a", "counter.aaa", ts(2))
    await timeline.async_record_creation("b", "counter.same", ts(2))
    await timeline.async_record_creation("c", "counter.deleted", ts(2))
    await monitoring.async_stop(ts(3), clean=True)
    rename = await timeline.async_append_rename(
        "a", "counter.aaa", "counter.bbb", ts(4), boundary_estimated=True,
    )
    offline_delete = await timeline.async_append_delete(
        "c", "counter.deleted", ts(4),
        boundary_estimated=True,
    )
    await monitoring.async_start(ts(4))
    absent, retained, uncertain = derive_interval_coverage(
        timeline.lifecycle_events_through("c", offline_delete["id"]),
    )
    _require(absent is None and len(retained) == 1 and retained[0]["stop"] == ts(3),
             "offline_delete_lost_known_prefix")
    _require(uncertain == [{"entity_id": "counter.deleted", "start": ts(3), "stop": ts(4)}],
             "offline_delete_gap_claimed")
    events = timeline.lifecycle_events_through("a", rename["id"])
    alias, known, unknown = derive_interval_coverage(events)
    _require(alias == "counter.bbb" and known[0]["start"] == ts(2) and known[0]["stop"] == ts(3),
             "pre_unload_interval_lost")
    _require(unknown == [
        {"entity_id": "counter.aaa", "start": ts(3), "stop": ts(4)},
        {"entity_id": "counter.bbb", "start": ts(3), "stop": ts(4)},
    ], "both_unknown_aliases_not_retained")
    _require(len(known) == 2 and known[-1]["stop"] is None, "active_interval_missing")
    same = await timeline.async_append_rename("b", "counter.same", "counter.new", ts(5))
    _, known, unknown = derive_interval_coverage(timeline.lifecycle_events_through("b", same["id"]))
    _require([(i["start"], i["stop"]) for i in known] == [
        (ts(2), ts(3)), (ts(4), ts(5)), (ts(5), None),
    ], "unchanged_alias_gap_not_partitioned")
    _require(unknown == [{"entity_id": "counter.same", "start": ts(3), "stop": ts(4)}],
             "unchanged_alias_gap_missing")
    deleted = await timeline.async_append_delete("a", "counter.bbb", ts(6))
    alias, known, unknown = derive_interval_coverage(timeline.lifecycle_events_through("a", deleted["id"]))
    _require(alias is None and [(i["start"], i["stop"]) for i in known] ==
             [(ts(2), ts(3)), (ts(4), ts(6))], "delete_gap_scope")
    await monitoring.async_stop(ts(7), clean=True)
    pre_coverage = [
        {"event_type": "create", "event_timestamp": ts(0), "entity_id": "counter.legacy"},
        {"event_type": "rename", "event_timestamp": ts(2), "previous_entity_id": "counter.legacy",
         "entity_id": "counter.legacy_new", "monitoring_windows": [(ts(1), None)]},
    ]
    _, known, unknown = derive_interval_coverage(pre_coverage)
    _require(known[0]["start"] == ts(1) and unknown[0]["start"] == ts(0), "retroactive_coverage")
    return {"known_closed_intervals": 2, "unknown_aliases": 2, "isolated": True}


async def async_test_monitoring_persistence(hass, trace, label: str) -> dict:
    timeline_store = _DiagnosticTimelineStore()
    watermark_store = _DiagnosticTimelineStore()
    timeline = EntityTimeline(hass, store=timeline_store)
    monitoring = MonitoringCoverage(hass, timeline, store=watermark_store)
    ts = _timeline_timestamp
    await monitoring.async_start(ts(1))
    initial_saves = timeline_store.saves
    await monitoring.async_checkpoint(ts(2), pending=False)
    _require(timeline_store.saves == initial_saves, "heartbeat_rewrote_timeline")
    _require((await watermark_store.async_load())["last_seen"] == ts(2), "watermark_not_saved")
    timeline_store.fail = True
    try:
        await timeline.async_record_creation("failed", "counter.failed", ts(3))
    except OSError:
        monitoring.invalidate()
    else:
        raise DiagnosticFailure("timeline_save_failure_not_propagated")
    _require(not await monitoring.async_checkpoint(ts(4), pending=False), "failed_event_extended_coverage")
    _require(timeline.latest_event("failed") is None, "failed_event_published")
    timeline_store.fail = False
    _require(await monitoring.async_stop(ts(5), clean=True) == ts(2), "failed_event_clean_stop")
    await monitoring.async_start(ts(6))
    watermark_store.fail = True
    try:
        await monitoring.async_checkpoint(ts(7), pending=False)
    except OSError:
        pass
    else:
        raise DiagnosticFailure("heartbeat_failure_not_propagated")
    _require(not timeline.monitoring_healthy and monitoring.last_seen == ts(6),
             "failed_heartbeat_advanced_watermark")
    watermark_store.fail = False
    reloaded = EntityTimeline(hass, store=timeline_store)
    await reloaded.async_load()
    recovered = MonitoringCoverage(hass, reloaded, store=watermark_store)
    _require(await recovered.async_recover(ts(8)) == ts(6), "failed_watermark_recovered_as_known")
    return {"timeline_heartbeat_writes": 0, "storage_failures": 2, "isolated": True}


async def async_run_diagnostics(hass, trace, test: str, hold_seconds: int, concurrent_tasks: int) -> ServiceResponse:
    """Execute predefined tests sequentially; retain single contention response."""
    routines = {
        "lock_cancellation": async_test_lock_cancellation,
        "lock_holder_cancellation": async_test_lock_holder_cancellation,
        "lock_exception": async_test_lock_exception,
        "lock_stress": async_test_lock_stress,
        "executor_cancellation": async_test_executor_cancellation,
        "timeline_lifecycle": async_test_timeline_lifecycle,
        "timeline_identity_reuse": async_test_timeline_identity_reuse,
        "timeline_baseline": async_test_timeline_baseline,
        "timeline_intervals": async_test_timeline_intervals,
        "timeline_persistence": async_test_timeline_persistence,
        "monitoring_lifecycle": async_test_monitoring_lifecycle,
        "monitoring_recovery": async_test_monitoring_recovery,
        "monitoring_gaps": async_test_monitoring_gaps,
        "monitoring_persistence": async_test_monitoring_persistence,
    }
    run_id = uuid4().hex[:12]
    started = monotonic()
    results = {}
    names = TEST_NAMES if test == "all" else (test,)
    stop_reason = None
    for name in names:
        begin = monotonic()
        prefix = f"TEST {name} run={run_id}"
        label = f"source=Diagnostics action={name} run={run_id}"
        lock = hass.data.get(f"{DOMAIN}.history_lock")
        if stop_reason is not None:
            result = {"test": name, "result": "SKIP", "reason": stop_reason}
        elif lock is not None and lock.locked():
            result = {"test": name, "result": "SKIP", "reason": "history_lock_busy"}
        else:
            await trace.async_write(f"{prefix} RUNNER START")
            try:
                async with asyncio.timeout(35):
                    if name == "lock_contention":
                        result = await async_test_lock_contention(
                            hass, trace, hold_seconds, concurrent_tasks
                        )
                    else:
                        details = await routines[name](hass, trace, label)
                        result = {"test": name, "result": "PASS", **details}
            except asyncio.CancelledError:
                await trace.async_write(f"{prefix} RUNNER CANCELLED")
                raise
            except TimeoutError:
                result = {"test": name, "result": "ERROR", "reason": "timeout"}
            except DiagnosticFailure as err:
                result = {"test": name, "result": "FAIL", "reason": str(err)}
            except ExceptionGroup as err:
                failures, unexpected = err.split(DiagnosticFailure)
                result = {"test": name, "result": "ERROR" if unexpected else "FAIL",
                          "reason": str(err), "details": repr(failures or unexpected)}
            except Exception as err:
                result = {"test": name, "result": "ERROR", "reason": type(err).__name__}
        result.setdefault("run_id", run_id)
        result.setdefault("elapsed_seconds", round(monotonic() - begin, 3))
        results[name] = result
        if result["result"] in {"FAIL", "ERROR"}:
            stop_reason = "previous_diagnostic_failure"
        await trace.async_write(
            f"{prefix} RUNNER {result['result']} elapsed={result['elapsed_seconds']}s "
            f"reason={result.get('reason', '-')}"
        )
    if test != "all":
        return results[test]

    counts = {status: sum(r["result"] == status for r in results.values())
              for status in ("PASS", "FAIL", "SKIP", "ERROR")}
    status = next((v for v in ("ERROR", "FAIL", "SKIP") if counts[v]), "PASS")
    summary = {"test": "all", "run_id": run_id, "result": status,
               "total": len(results), "passed": counts["PASS"], "failed": counts["FAIL"],
               "skipped": counts["SKIP"], "errors": counts["ERROR"],
               "elapsed_seconds": round(monotonic() - started, 3), "tests": results}
    await trace.async_write(
        f"TEST all run={run_id} {status} passed={counts['PASS']}/{len(results)} "
        f"failed={counts['FAIL']} skipped={counts['SKIP']} errors={counts['ERROR']} "
        f"elapsed={summary['elapsed_seconds']}s"
    )
    return summary


def async_register_diagnostics(
    hass: HomeAssistant, trace: TraceLog
) -> Callable[[], Awaitable[None]]:
    """Register one administrator-only action; return its unload cleanup."""
    active: asyncio.Task | None = None
    closing = False

    async def handle(call: ServiceCall) -> ServiceResponse:
        nonlocal active
        if closing:
            raise HomeAssistantError("Diagnostics are unloading")
        if active is not None:
            raise HomeAssistantError("A diagnostic test is already running")
        lock = hass.data.get(f"{DOMAIN}.history_lock")
        if lock is not None and lock.locked():
            raise HomeAssistantError("History operation active; run the test when Migrator is idle")
        # Schema admits only predefined tests; never execute supplied code.
        active = asyncio.create_task(async_run_diagnostics(
            hass, trace, call.data["test"], call.data["hold_seconds"], call.data["concurrent_tasks"]
        ))
        try:
            return await active
        finally:
            active = None

    async_register_admin_service(
        hass, DOMAIN, SERVICE_RUN_TEST, handle,
        schema=RUN_TEST_SCHEMA, supports_response=SupportsResponse.OPTIONAL,
    )

    async def unregister() -> None:
        nonlocal closing
        closing = True
        hass.services.async_remove(DOMAIN, SERVICE_RUN_TEST)
        task = active
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return unregister
