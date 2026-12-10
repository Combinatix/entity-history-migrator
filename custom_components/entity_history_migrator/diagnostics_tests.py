"""Non-destructive diagnostics of the running HA instance and its history lock."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import partial
from time import monotonic
from uuid import uuid4

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .const import DOMAIN
from .helpers import async_history_operation
from .migrator.ownership import analyze_ownership
from .trace import TraceLog

SERVICE_RUN_TEST = "run_test"
SERVICE_ANALYZE_OWNERSHIP = "analyze_ownership"
OWNERSHIP_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Optional("registry_entry_id"): vol.All(str, vol.Length(min=1)),
})
TEST_NAMES = ("lock_contention",)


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


async def async_run_diagnostics(hass, trace, test: str, hold_seconds: int, concurrent_tasks: int) -> ServiceResponse:
    """Run live-instance checks; retain the all-summary and single-test responses."""
    run_id = uuid4().hex[:12]
    started = monotonic()
    results = {}
    names = TEST_NAMES if test == "all" else (test,)
    stop_reason = None
    for name in names:
        begin = monotonic()
        prefix = f"TEST {name} run={run_id}"
        lock = hass.data.get(f"{DOMAIN}.history_lock")
        if stop_reason is not None:
            result = {"test": name, "result": "SKIP", "reason": stop_reason}
        elif lock is not None and lock.locked():
            result = {"test": name, "result": "SKIP", "reason": "history_lock_busy"}
        else:
            await trace.async_write(f"{prefix} RUNNER START")
            try:
                async with asyncio.timeout(35):
                    result = await async_test_lock_contention(
                        hass, trace, hold_seconds, concurrent_tasks
                    )
            except asyncio.CancelledError:
                await trace.async_write(f"{prefix} RUNNER CANCELLED")
                raise
            except TimeoutError:
                result = {"test": name, "result": "ERROR", "reason": "timeout"}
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


def _analyze_and_verify(entity_id, registry_entry_id, *, backend,
                        lifecycle_groups, monitoring_windows) -> dict:
    """Compare OA with two independent full-alias counts, without changing OA."""
    before = backend.count_all_records(entity_id)
    result = analyze_ownership(
        entity_id, registry_entry_id, backend=backend,
        lifecycle_groups=lifecycle_groups, monitoring_windows=monitoring_windows,
    )
    after = backend.count_all_records(entity_id)
    counts = [segment["record_count"] for segment in result["segments"]]
    if any(type(count) is not int or count < 0 for count in (before, after, *counts)):
        raise ValueError("Invalid physical record count in ownership verification")
    analyzed = sum(counts)
    difference = analyzed - after
    # The shared history lock excludes EHM writes, not external InfluxDB
    # writers or retention. A changed total makes the comparison inconclusive.
    status = "inconclusive" if before != after else "pass" if difference == 0 else "fail"
    return {
        **result,
        "verification": {
            "database_record_count_before": before,
            "database_record_count": after,
            "oa_record_count": analyzed,
            "difference": difference,
            "status": status,
            "passed": status == "pass",
        },
    }


async def async_analyze_history(hass, entry, trace, data) -> ServiceResponse:
    """Inspect actual linked history with a detached, observed lifecycle snapshot."""
    async with async_history_operation(hass, trace, "ownership_analysis"):
        state = hass.data[DOMAIN][entry.entry_id]
        timeline = state["timeline"]
        pending = state["lifecycle_pending"]
        if not timeline.monitoring_healthy or pending():
            raise HomeAssistantError("Lifecycle evidence is not settled; retry when idle")
        entity_id = data["entity_id"]
        registry_entry_id = data.get("registry_entry_id")
        if registry_entry_id is None:
            current = er.async_get(hass).async_get(entity_id)
            if current is None:
                raise HomeAssistantError("Supply registry_entry_id when the alias is not registered")
            registry_entry_id = current.id

        snapshot = (timeline.entries(), timeline.monitoring_events())
        groups = timeline.grouped()
        observed_through = datetime.now(UTC).isoformat()
        windows = [(start, stop if stop is not None else observed_through)
                   for start, stop in timeline.monitoring_windows()]
        result = await hass.async_add_executor_job(partial(
            _analyze_and_verify, entity_id, registry_entry_id,
            backend=state["backend"], lifecycle_groups=groups, monitoring_windows=windows,
        ))
        if (not timeline.monitoring_healthy or pending()
                or snapshot != (timeline.entries(), timeline.monitoring_events())):
            raise HomeAssistantError("Lifecycle evidence changed during analysis; run again")
        return result


def async_register_diagnostics(
    hass: HomeAssistant, trace: TraceLog, *, entry=None
) -> Callable[[], Awaitable[None]]:
    """Register administrator diagnostics; serialize live probes and E2E runs."""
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

    if entry is not None:
        async def handle_ownership(call: ServiceCall) -> ServiceResponse:
            nonlocal active
            if closing or active is not None:
                raise HomeAssistantError("Diagnostics busy or unloading")
            lock = hass.data.get(f"{DOMAIN}.history_lock")
            if lock is not None and lock.locked():
                raise HomeAssistantError("History operation active; run analysis while idle")
            active = asyncio.create_task(async_analyze_history(hass, entry, trace, call.data))
            try:
                return await active
            finally:
                active = None

        async_register_admin_service(
            hass, DOMAIN, SERVICE_ANALYZE_OWNERSHIP, handle_ownership,
            schema=OWNERSHIP_SCHEMA, supports_response=SupportsResponse.ONLY,
        )

        from .diagnostics_e2e import E2E_SERVICE, E2E_SCHEMA, async_run_e2e

        async def handle_e2e(call: ServiceCall) -> ServiceResponse:
            nonlocal active
            if closing or active is not None:
                raise HomeAssistantError("Diagnostics busy or unloading")
            if call.data["confirm_test_writes"] is not True:
                raise HomeAssistantError("Explicit confirmation of test writes is required")
            lock = hass.data.get(f"{DOMAIN}.history_lock")
            if lock is not None and lock.locked():
                raise HomeAssistantError("History operation active; run E2E while idle")
            active = asyncio.create_task(async_run_e2e(hass, entry, trace, call.data["test"]))
            try:
                return await active
            finally:
                active = None

        async_register_admin_service(
            hass, DOMAIN, E2E_SERVICE, handle_e2e,
            schema=E2E_SCHEMA, supports_response=SupportsResponse.OPTIONAL,
        )

    async def unregister() -> None:
        nonlocal closing
        closing = True
        hass.services.async_remove(DOMAIN, SERVICE_RUN_TEST)
        if entry is not None:
            hass.services.async_remove(DOMAIN, E2E_SERVICE)
            hass.services.async_remove(DOMAIN, SERVICE_ANALYZE_OWNERSHIP)
        task = active
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return unregister
