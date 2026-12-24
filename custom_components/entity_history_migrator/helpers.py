"""Small shared Home Assistant helpers."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import copy_context
from time import monotonic
from uuid import uuid4

from .const import DOMAIN
from .trace import HISTORY_TRACE

from homeassistant.components.sensor import UNIT_CONVERTERS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util


def orphanic_device_info(entry) -> dict:
    """Return fresh device metadata for all Orphanic platforms."""
    return {
        "identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")},
        "name": "Orphanic",
        "manufacturer": "Combinatix",
    }


def unit_classes(unit: str) -> set[str]:
    """Return every HA conversion class that recognizes this unit."""
    return {
        converter.UNIT_CLASS
        for converter in UNIT_CONVERTERS.values()
        if unit in converter.VALID_UNITS
    }


def format_timestamp(value: str | None) -> str:
    """Format a display timestamp using Home Assistant's local timezone."""
    if not value:
        return "—"
    try:
        parsed = dt_util.parse_datetime(value)
        if parsed is not None:
            return dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z")
    except (TypeError, ValueError):
        pass
    return "Unavailable"


async def _async_lock_trace(trace, message: str) -> None:
    """Diagnostic failures must not change history operation outcomes."""
    if trace is None:
        return
    try:
        await trace.async_write(message)
    except Exception:  # noqa: BLE001
        # TraceLog reports write errors; never let diagnostics break the lock.
        trace.log_failure()


@asynccontextmanager
async def async_history_operation(hass, trace, label: str, *, verbose: bool = False):
    """Serialize a complete history operation, independently of worker lifetime.

    The lock is shared across entry reloads. Never acquire it while holding
    a Timeline or Journal lock; these stores remain available to lifecycle
    listeners while database work is in progress.
    """
    lock = hass.data.setdefault(f"{DOMAIN}.history_lock", asyncio.Lock())
    operation = uuid4().hex[:12]
    context = f"op={operation} {label}"
    started = monotonic()
    try:
        if lock.locked():
            await _async_lock_trace(trace, f"LOCK WAIT {context}")
        await lock.acquire()
    except asyncio.CancelledError:
        await _async_lock_trace(trace, f"LOCK CANCELLED {context} phase=waiting")
        raise

    acquired = monotonic()
    token = HISTORY_TRACE.set((trace, operation))
    outcome = "ok"
    try:
        if verbose:
            await _async_lock_trace(
                trace, f"LOCK ACQUIRED {context} waited={acquired - started:.3f}s"
            )
        yield
    except asyncio.CancelledError:
        outcome = "cancelled"
        await _async_lock_trace(trace, f"LOCK CANCELLED {context} phase=active")
        raise
    except Exception:
        outcome = "error"
        raise
    finally:
        try:
            if verbose or outcome != "ok":
                await _async_lock_trace(
                    trace,
                    f"LOCK RELEASED {context} held={monotonic() - acquired:.3f}s outcome={outcome}",
                )
        finally:
            HISTORY_TRACE.reset(token)
            lock.release()


async def async_run_write(hass, action, *args):
    """Drain an executor mutation before releasing its surrounding lock.

    Copy the operation trace context explicitly into the executor thread.
    Repeated cancellation must not permit another writer to enter early.
    """
    context = copy_context()
    work = hass.async_add_executor_job(context.run, action, *args)
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not work.cancelled():
            work.exception()  # Retrieve a late failure before propagating cancellation.
        raise


def registry_target_is_current(
    hass: HomeAssistant,
    registry_entry_id: str,
    target_entity_id: str,
) -> bool:
    """Confirm the target still names the same Entity Registry entry."""
    registry = er.async_get(hass)
    registry_entry = registry.async_get(target_entity_id)
    return registry_entry is not None and registry_entry.id == registry_entry_id


def claimed_job_current(hass, timeline, journal, job, status: str) -> bool:
    """Revalidate a detached claim after waiting for another operation."""
    registry_id = job["registry_entry_id"]
    revision = job["timeline_event_id"]
    return (
        timeline.current_rename_revision(registry_id) == revision
        and registry_target_is_current(hass, registry_id, job["new_entity_id"])
        and any(item["timeline_event_id"] == revision and item["status"] == status
                for item in journal.current_entries(timeline))
    )
