"""Timeline analyzer and migration orchestrator for Entity History Migrator."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import time
from typing import TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .backends.base import HistoryBackend, LedgerEntry
from .const import (
    CONF_CREATE_DELETION_REPAIR,
    CONF_MIGRATION_DELAY,
    CONF_TRACE_LOG_ENABLED,
    DEFAULT_CREATE_DELETION_REPAIR,
    DEFAULT_MIGRATION_DELAY,
    DEFAULT_TRACE_LOG_ENABLED,
    DOMAIN,
    INTER_JOB_DELAY,
    MIGRATION_TIMEOUT,
    STATUS_ANALYZING,
    STATUS_MIGRATING,
    STATUS_CONFLICT,
    STATUS_FAILED,
    STATUS_NO_SOURCE,
    STATUS_READY,
    VERSION,
    WORKER_POLL_INTERVAL,
)
from .migrator.journal import DeletionRequest, ProcessingJournal
from .migrator.ownership import (
    GapCheck, OwnershipInterval, OwnershipTimelineError, derive_ownership_intervals,
    derive_interval_coverage, monitoring_gap_checks,
)
from .migrator.ledger import (
    DeletionPlanChanged,
    append_archive_record,
    append_segment_state,
    delete_deletion_history,
    ensure_ledger,
    keep_deletion_history,
    latest_segment_states,
    owner_interval_states,
    assert_exclusive_scope,
    append_operation_marker,
)
from .migrator.repairs import (
    async_create_deletion_issue,
    async_remove_deletion_issue,
    async_sync_conflict_issues,
)
from .migrator.timeline import EntityTimeline, TimelineEvent
from .helpers import async_history_operation, async_run_write as _async_run_write, unit_classes
from .trace import TraceLog

_LOGGER = logging.getLogger(f"{__package__}.engine.worker")

_EPOCH = "1970-01-01T00:00:00.000000Z"


class TimelineError(Exception):
    """The observed rename events do not form one continuous timeline."""


class WriteVerificationError(Exception):
    """A copy/delete verification step did not match the expected counts."""


class WindowSnapshot(TypedDict):
    """Current source/target counts for one migration window."""

    source_records: int
    target_records: int


class WindowCount(TypedDict):
    """Read-only counts for one historical ownership interval."""

    entity_id: str
    logical_entity_id: str
    start: str
    stop: str
    segment_id: str | None
    segment_revision: int
    source_records: int
    unknown_target_records: int
    source_measurements: int
    unknown_target_measurements: int
    source_units: list[str]
    target_units: list[str]


class AnalysisResult(TypedDict):
    """Read-only history backend analysis for one registry timeline."""

    current_entity_id: str
    event_count: int
    windows: list[WindowCount]
    unknown_intervals: list[dict[str, str]]
    gap_checks: list[GapCheck]
    source_records: int
    unknown_target_records: int
    source_measurements: int
    unknown_target_measurements: int
    ready_windows: int
    no_source_windows: int
    conflict_windows: int
    source_units: list[str]
    target_units: list[str]
    current_unit: str | None
    current_unit_known: bool
    merge_allowed: bool
    merge_block_reason: str | None
    duration_seconds: float


def _merge_units_compatible(
    source_units: set[str],
    target_units: set[str],
    current_unit: str | None,
    current_unit_known: bool,
) -> tuple[bool, str | None]:
    """Check that known units all represent the same physical quantity.

    A unitless current HA entity is intentionally unrestricted. Multiple
    historical units are valid when HA recognizes them as convertible within
    one unit class (for example V/mV or °C/°F).
    """
    if current_unit_known and current_unit is None:
        return True, None

    detected = set(source_units) | set(target_units)
    if current_unit is not None:
        detected.add(current_unit)
    if len(detected) <= 1:
        return True, None

    class_sets = [unit_classes(unit) for unit in detected]
    if all(class_sets):
        common = set.intersection(*class_sets)
        if common:
            return True, None

    # Unknown/custom units are still safe when the literal unit is identical;
    # reaching this point means at least two different units could not be shown
    # to belong to one HA conversion class.
    return (
        False,
        "Detected source/target units do not belong to one compatible "
        "Home Assistant unit class",
    )


def _derive_intervals(
    events: tuple[TimelineEvent, ...],
) -> tuple[str, list[OwnershipInterval]]:
    """Derive proven ownership intervals from rename/delete/restore facts."""
    try:
        current_entity_id, intervals = derive_ownership_intervals(events)
    except OwnershipTimelineError as err:
        raise TimelineError(str(err)) from err

    if current_entity_id is None:
        raise TimelineError("Timeline ends while the registry entry is deleted")
    return current_entity_id, intervals  # type: ignore[return-value]


def _historical_windows(
    current_entity_id: str,
    intervals: list[OwnershipInterval],
) -> list[OwnershipInterval]:
    """Return every closed logical interval before the current live interval.

    A known alias does not make every record under that name trusted. Only the
    exact ownership interval belongs to this registry identity. Records can also
    have been physically moved by an earlier migration, so physical location is
    resolved from the database ledger rather than inferred from the alias.
    """
    del current_entity_id
    return [interval for interval in intervals if interval["stop"] is not None]


def _window_snapshot(
    backend: HistoryBackend,
    source_entity_id: str,
    target_entity_id: str,
    *,
    start: str,
    stop: str,
) -> WindowSnapshot:
    """Read source and target counts through the configured backend."""
    return {
        "source_records": backend.count_records(
            source_entity_id, start=start, stop=stop
        ),
        "target_records": backend.count_records(
            target_entity_id, start=start, stop=stop
        ),
    }


def _registry_target_is_current(
    hass: HomeAssistant,
    registry_entry_id: str,
    target_entity_id: str,
) -> bool:
    """Confirm the target still names the same Entity Registry entry."""
    registry = er.async_get(hass)
    registry_entry = registry.async_get(target_entity_id)
    return registry_entry is not None and registry_entry.id == registry_entry_id


async def _async_build_write_plan(
    hass: HomeAssistant, backend: HistoryBackend, job,
    current_entity_id: str, intervals: list[OwnershipInterval],
) -> list[dict[str, object]]:
    """Require the persisted whole-segment plan, never reconstruct approval."""
    raw = job.get("analysis_windows")
    if not isinstance(raw, list) or not raw:
        raise WriteVerificationError("Missing persisted per-window write plan")
    known_keys = {(w["entity_id"], w["start"], w["stop"])
                  for w in intervals if w["stop"] is not None}
    plan = []
    for item in raw:
        if not isinstance(item, dict):
            raise WriteVerificationError("Invalid persisted write plan")
        w = {
            "entity_id": str(item["entity_id"]),
            "logical_entity_id": str(item.get("logical_entity_id", item["entity_id"])),
            "start": str(item["start"]), "stop": str(item["stop"]),
            "segment_id": item.get("segment_id"),
            "segment_revision": int(item.get("segment_revision", 0)),
            "target_segment_id": item.get("target_segment_id"),
            "source_records": int(item["source_records"]),
            "unknown_target_records": int(item["unknown_target_records"]),
        }
        if (w["logical_entity_id"], w["start"], w["stop"]) not in known_keys:
            raise WriteVerificationError("Persisted write plan is outside Known ownership intervals")
        if not (w["source_records"] or w["unknown_target_records"]):
            continue
        if w["entity_id"] == current_entity_id:
            raise WriteVerificationError("Source already names the current target")
        if w["source_records"] and (not w["segment_id"] or w["segment_revision"] < 1):
            raise WriteVerificationError("Missing approved segment identity/revision")
        if w["unknown_target_records"] and not w["target_segment_id"]:
            raise WriteVerificationError("Missing approved conflict segment identity")
        if backend is not None:
            if w["source_records"]:
                sid = str(w["segment_id"])
                rows = await hass.async_add_executor_job(backend.list_ledger_entries_by_segment, sid)
                state = latest_segment_states(rows).get(sid)
                if (state is None or state["registry_entry_id"] != job["registry_entry_id"]
                        or state["logical_entity_id"] != w["logical_entity_id"]
                        or state["start"] != w["start"] or state["stop"] != w["stop"]
                        or state["segment_state"] != "normal"):
                    raise WriteVerificationError("Approved source is not a complete owned segment")
                previous = (state["segment_revision"] == w["segment_revision"]
                            and state["physical_entity_id"] == w["entity_id"])
                done = (state["segment_revision"] == w["segment_revision"] + 1
                        and state["operation_id"] == job["operation_id"]
                        and state["physical_entity_id"] == current_entity_id)
                if not (previous or done):
                    raise WriteVerificationError("Approved segment revision changed")
            # The old conflict policy may only operate on untracked target
            # history in this development build.
            allowed = {str(sid) for sid in (w["segment_id"], w["target_segment_id"]) if sid}
            for alias in (w["entity_id"], current_entity_id):
                await hass.async_add_executor_job(
                    assert_exclusive_scope, backend, alias, w["start"], w["stop"], allowed)
            if w["target_segment_id"]:
                rows = await hass.async_add_executor_job(
                    backend.list_ledger_entries_by_segment, w["target_segment_id"])
                if rows:
                    state = latest_segment_states(rows)[w["target_segment_id"]]
                    if (state["operation_id"] != job["operation_id"]
                            or state["segment_revision"] != 1
                            or state["segment_state"] not in {"archived", "deleted"}
                            or state["start"] != w["start"] or state["stop"] != w["stop"]
                            or state["logical_entity_id"] != current_entity_id
                            or state["registry_entry_id"] != "unknown"):
                        raise WriteVerificationError("Conflict segment identity changed")
        if any(other["start"] < w["stop"] and w["start"] < other["stop"] for other in plan):
            raise WriteVerificationError("Approved migration windows overlap")
        plan.append(w)
    return plan


def _require_archive_target_unused(hass, archive_entity_id: str) -> None:
    """Archive alias must not identify a live HA entity."""
    if er.async_get(hass).async_get(archive_entity_id) is not None or hass.states.get(archive_entity_id) is not None:
        raise WriteVerificationError("Archive Entity ID is no longer unused")


async def _async_process_segment_write(hass, timeline, journal, trace, backend, job,
                                       operation: str) -> None:
    """Execute the existing resolution policy with whole-segment write evidence.

    Counts are the existing backend verification mechanism, not proof of
    exact point content. Missing recovery evidence must stop further writes.
    """
    owner, revision = job["registry_entry_id"], job["timeline_event_id"]
    operation_id, target = job["operation_id"], job["new_entity_id"]
    archive = job.get("custom_target_entity_id") if operation == "custom_target" else None
    expected_source = int(job.get("write_expected_records", 0))
    expected_conflict = int(job.get("write_expected_target_records", 0))

    def require_current():
        if (timeline.latest_rename_revision(owner) != revision
                or not _registry_target_is_current(hass, owner, target)
                or not timeline.monitoring_healthy):
            raise WriteVerificationError("Registry revision or monitoring changed")
        if archive:
            _require_archive_target_unused(hass, archive)

    async def count(alias, start, stop):
        return await hass.async_add_executor_job(
            lambda: backend.count_records(alias, start=start, stop=stop))

    try:
        if not backend.write_enabled:
            raise WriteVerificationError("Backend writes are disabled")
        if operation not in {"ready", "delete", "custom_target"}:
            raise WriteVerificationError("Unsupported segment operation")
        if operation == "custom_target" and (not archive or archive == target):
            raise WriteVerificationError("Invalid archive alias")
        require_current()
        current, intervals = _derive_intervals(timeline.lifecycle_events_through(owner, revision))
        if current != target:
            raise WriteVerificationError("Persisted target changed")
        plan = await _async_build_write_plan(hass, backend, job, target, intervals)
        if (not plan or sum(w["source_records"] for w in plan) != expected_source
                or sum(w["unknown_target_records"] for w in plan) != expected_conflict):
            raise WriteVerificationError("Persisted plan totals changed")
        if operation == "ready" and expected_conflict:
            raise WriteVerificationError("Ready write contains target conflicts")
        if archive:
            if any(w["entity_id"] == archive for w in plan):
                raise WriteVerificationError("Archive alias is also a source alias")
            for w in plan:
                allowed = {str(w["target_segment_id"])} if w["target_segment_id"] else set()
                await hass.async_add_executor_job(
                    assert_exclusive_scope, backend, archive, w["start"], w["stop"], allowed)

        evidence = await hass.async_add_executor_job(backend.list_ledger_entries_by_operation, operation_id)
        markers = {}
        for row in evidence:
            if row["record_type"] != "marker":
                continue
            if row["registry_entry_id"] != owner or row["timeline_event_id"] != revision:
                raise WriteVerificationError("Operation marker identity mismatch")
            if row["marker"] in markers:
                raise WriteVerificationError("Duplicate operation marker")
            markers[row["marker"]] = row["record_count"]

        async def mark(name, records=0):
            if name in markers:
                if markers[name] != records:
                    raise WriteVerificationError("Operation marker count mismatch")
                return
            await _async_run_write(hass, lambda: append_operation_marker(
                backend, registry_entry_id=owner, timeline_event_id=revision,
                operation_id=operation_id, entity_id=target,
                timestamp=job["rename_timestamp"], marker=name, record_count=records))
            markers[name] = records

        def has_mark(name, records):
            if name not in markers:
                return False
            if markers[name] != records:
                raise WriteVerificationError("Operation marker count mismatch")
            return True

        committed_segments = {row["segment_id"]: row for row in evidence
                              if row["record_type"] == "segment"}
        if "migration_complete" in markers:
            for w in plan:
                if ((w["source_records"] and w["segment_id"] not in committed_segments)
                        or (w["unknown_target_records"] and w["target_segment_id"] not in committed_segments)):
                    raise WriteVerificationError("Completed operation lacks segment evidence")
        if "migration_started" not in markers:
            if evidence:
                raise WriteVerificationError("Operation evidence exists without start marker")
            for w in plan:
                if (await count(w["entity_id"], w["start"], w["stop"]) != w["source_records"]
                        or await count(target, w["start"], w["stop"]) != w["unknown_target_records"]):
                    raise WriteVerificationError("Physical history changed after approval")
            if archive and await hass.async_add_executor_job(backend.count_all_history, archive):
                raise WriteVerificationError("Archive alias contains existing history")
            require_current()
        await mark("migration_started", expected_source + expected_conflict)
        await trace.async_write(
            f"WRITE START operation={operation_id} action={operation} registry={owner} "
            f"revision={revision} current={target} windows={len(plan)}")

        for w in plan:
            require_current()
            source, start, stop = str(w["entity_id"]), str(w["start"]), str(w["stop"])
            src_expected, conflict = int(w["source_records"]), int(w["unknown_target_records"])
            sid, target_sid = str(w["segment_id"]), str(w["target_segment_id"])
            source_now = await count(source, start, stop)
            target_now = await count(target, start, stop)
            archive_now = await count(archive, start, stop) if archive else 0
            if (sid in committed_segments or "migration_complete" in markers) and (
                    source_now != 0 or target_now != src_expected):
                raise WriteVerificationError("Data changed after the segment was committed")
            cleared = f"target_cleared:{target_sid}"
            target_intent = f"target_delete_intent:{target_sid}"
            archive_verified = f"archive_copy_count_verified:{target_sid}"

            if conflict:
                if not has_mark(cleared, conflict):
                    if source_now != src_expected or target_now not in (0, conflict):
                        raise WriteVerificationError("Ambiguous conflict recovery state")
                    if archive:
                        if not has_mark(archive_verified, conflict):
                            if archive_now != 0 or target_now != conflict:
                                raise WriteVerificationError("Archive copy lacks verification evidence")
                            require_current()
                            await _async_run_write(hass, lambda: backend.copy_records(
                                target, archive, start=start, stop=stop))
                            if (await count(archive, start, stop) != conflict
                                    or await count(target, start, stop) != conflict):
                                raise WriteVerificationError("Archive COPY count verification failed")
                            await mark(archive_verified, conflict)
                            await trace.async_write(f"WRITE ARCHIVE COPY VERIFIED operation={operation_id} segment={target_sid}")
                        elif archive_now != conflict:
                            raise WriteVerificationError("Verified archive content count changed")
                    if target_now:
                        if has_mark(target_intent, conflict):
                            raise WriteVerificationError("Target contains data after a prior deletion intent")
                        require_current()
                        if (await count(target, start, stop) != conflict
                                or await count(source, start, stop) != src_expected):
                            raise WriteVerificationError("Target changed before conflict deletion")
                        await mark(target_intent, conflict)
                        require_current()
                        await _async_run_write(hass, lambda: backend.delete_records(target, start=start, stop=stop))
                    elif not has_mark(target_intent, conflict):
                        raise WriteVerificationError("Target disappeared without deletion intent")
                    if await count(target, start, stop):
                        raise WriteVerificationError("Conflict DELETE count verification failed")
                    await mark(cleared, conflict)
                    await trace.async_write(f"WRITE CONFLICT TARGET DELETE VERIFIED operation={operation_id} segment={target_sid}")
                if archive:
                    if not has_mark(archive_verified, conflict) or await count(archive, start, stop) != conflict:
                        raise WriteVerificationError("Archive verification evidence is incomplete")
                    await _async_run_write(hass, lambda: append_archive_record(
                        backend, registry_entry_id=owner, timeline_event_id=revision,
                        operation_id=operation_id, logical_entity_id=target,
                        archive_entity_id=archive, start=start, stop=stop,
                        record_count=conflict, segment_id=target_sid))
                else:
                    await _async_run_write(hass, lambda: append_segment_state(
                        backend, registry_entry_id="unknown", timeline_event_id=revision,
                        operation_id=operation_id, logical_entity_id=target,
                        physical_entity_id=target, start=start, stop=stop, record_count=0,
                        segment_id=target_sid, segment_revision=1, segment_state="deleted"))
            elif archive and archive_now:
                raise WriteVerificationError("Unexpected archive data in non-conflict window")

            source_now = await count(source, start, stop)
            target_now = await count(target, start, stop)
            if not src_expected:
                if source_now or target_now:
                    raise WriteVerificationError("Unexpected data in empty source window")
                continue
            copy_verified = f"copy_count_verified:{sid}"
            source_intent = f"source_delete_intent:{sid}"
            if not has_mark(copy_verified, src_expected):
                if source_now != src_expected or target_now != 0:
                    raise WriteVerificationError("Source COPY lacks verification evidence")
                require_current()
                await _async_run_write(hass, lambda: backend.copy_records(
                    source, target, start=start, stop=stop))
                if (await count(source, start, stop) != src_expected
                        or await count(target, start, stop) != src_expected):
                    raise WriteVerificationError("Source COPY count verification failed")
                await mark(copy_verified, src_expected)
                await trace.async_write(f"WRITE COPY VERIFIED operation={operation_id} segment={sid} records={src_expected}")
            elif source_now not in (0, src_expected) or target_now != src_expected:
                raise WriteVerificationError("Verified source/target count changed")
            source_now = await count(source, start, stop)
            if source_now:
                if has_mark(source_intent, src_expected):
                    raise WriteVerificationError("Source contains data after a prior deletion intent")
                require_current()
                if source_now != src_expected or await count(target, start, stop) != src_expected:
                    raise WriteVerificationError("Source changed before DELETE")
                await mark(source_intent, src_expected)
                require_current()
                await _async_run_write(hass, lambda: backend.delete_records(source, start=start, stop=stop))
            elif not has_mark(source_intent, src_expected):
                raise WriteVerificationError("Source disappeared without deletion intent")
            if await count(source, start, stop) or await count(target, start, stop) != src_expected:
                raise WriteVerificationError("Source DELETE count verification failed")
            await _async_run_write(hass, lambda: append_segment_state(
                backend, registry_entry_id=owner, timeline_event_id=revision,
                operation_id=operation_id, logical_entity_id=w["logical_entity_id"],
                physical_entity_id=target, start=start, stop=stop, record_count=src_expected,
                segment_id=sid, segment_revision=int(w["segment_revision"]) + 1))
            await trace.async_write(f"WRITE DELETE VERIFIED operation={operation_id} segment={sid} records={src_expected}")

        for w in plan:
            if (await count(w["entity_id"], w["start"], w["stop"])
                    or await count(target, w["start"], w["stop"]) != w["source_records"]):
                raise WriteVerificationError("Final source/target counts changed")
            if archive and await count(archive, w["start"], w["stop"]) != w["unknown_target_records"]:
                raise WriteVerificationError("Final archive count changed")
        if archive and await hass.async_add_executor_job(backend.count_all_history, archive) != expected_conflict:
            raise WriteVerificationError("Archive contains unexpected history")
        await mark("migration_complete")
        completed = await journal.async_mark_write_completed(revision, timeline)
        await trace.async_write(f"WRITE {'DONE' if completed else 'STALE'} operation={operation_id} registry={owner}")
    except Exception as err:  # noqa: BLE001
        error = f"{type(err).__name__}: {err}"
        await journal.async_mark_write_failed(revision, error)
        _LOGGER.error("Segment history write failed for registry %s: %s", owner, error)
        await trace.async_write(f"WRITE FAILED operation={operation_id} registry={owner} error={error}")


async def _async_process_ready_write(hass, timeline, journal, trace, backend, job) -> None:
    await _async_process_segment_write(hass, timeline, journal, trace, backend, job, "ready")


async def _async_process_delete_write(hass, timeline, journal, trace, backend, job) -> None:
    await _async_process_segment_write(hass, timeline, journal, trace, backend, job, "delete")


async def _async_process_custom_target_write(hass, timeline, journal, trace, backend, job) -> None:
    await _async_process_segment_write(hass, timeline, journal, trace, backend, job, "custom_target")


async def _async_process_merge_write(hass, timeline, journal, trace, backend, job) -> None:
    """Reject even a stale or directly supplied Merge approval."""
    await journal.async_mark_write_failed(job["timeline_event_id"], "Merge is disabled in 0.9.4-dev.1")


def _run_analysis(
    backend: HistoryBackend,
    events: tuple[TimelineEvent, ...],
    ledger_entries: list[LedgerEntry],
    current_unit: str | None,
    current_unit_known: bool,
) -> AnalysisResult:
    """Analyze one registry timeline using logical ownership + physical ledger state."""
    started = time.monotonic()
    try:
        current_entity_id, intervals, unknown_intervals = derive_interval_coverage(events)
    except OwnershipTimelineError as err:
        raise TimelineError(str(err)) from err
    if current_entity_id is None:
        raise TimelineError("Timeline ends while the registry entry is deleted")
    windows = _historical_windows(current_entity_id, intervals)
    states = owner_interval_states(ledger_entries, events[-1]["registry_entry_id"])

    window_counts: list[WindowCount] = []

    for interval in windows:
        stop = interval["stop"]
        if stop is None:
            continue

        state = states.get((interval["entity_id"], interval["start"], stop))
        if state is not None and state["segment_state"] != "normal":
            continue
        physical_source = (
            state["physical_entity_id"] if state is not None else interval["entity_id"]
        )

        physical_records, physical_units = backend.count_records_and_units(
            physical_source,
            start=interval["start"],
            stop=stop,
        )

        if physical_source == current_entity_id:
            # This exact segment was already migrated to the current alias. It
            # is trusted history, not an unknown target conflict and does not
            # need another COPY.
            source_records = 0
            source_measurements = 0
            source_units: set[str] = set()
            unknown_target_records = 0
            unknown_target_measurements = 0
            target_units: set[str] = set()
        else:
            source_records = physical_records
            source_units = physical_units
            source_measurements = (
                backend.count_measurements(
                    physical_source,
                    start=interval["start"],
                    stop=stop,
                )
                if source_records > 0
                else 0
            )
            unknown_target_records, target_units = backend.count_records_and_units(
                current_entity_id,
                start=interval["start"],
                stop=stop,
            )
            unknown_target_measurements = (
                backend.count_measurements(
                    current_entity_id,
                    start=interval["start"],
                    stop=stop,
                )
                if unknown_target_records > 0
                else 0
            )

        window_counts.append(
            {
                "entity_id": physical_source,
                "logical_entity_id": interval["entity_id"],
                "start": interval["start"],
                "stop": stop,
                "segment_id": state["segment_id"] if state else None,
                "segment_revision": state["segment_revision"] if state else 0,
                "source_records": source_records,
                "unknown_target_records": unknown_target_records,
                "source_measurements": source_measurements,
                "unknown_target_measurements": unknown_target_measurements,
                "source_units": sorted(source_units),
                "target_units": sorted(target_units),
            }
        )

    source_records = sum(item["source_records"] for item in window_counts)
    unknown_target_records = sum(
        item["unknown_target_records"] for item in window_counts
    )
    source_measurements = sum(item["source_measurements"] for item in window_counts)
    unknown_target_measurements = sum(
        item["unknown_target_measurements"] for item in window_counts
    )

    ready_windows = sum(
        1
        for item in window_counts
        if item["source_records"] > 0 and item["unknown_target_records"] == 0
    )
    no_source_windows = sum(
        1
        for item in window_counts
        if item["source_records"] == 0 and item["unknown_target_records"] == 0
    )
    conflict_windows = sum(
        1 for item in window_counts if item["unknown_target_records"] > 0
    )

    source_units = {
        unit for item in window_counts for unit in item["source_units"]
    }
    target_units = {
        unit
        for item in window_counts
        for unit in item["target_units"]
        if item["unknown_target_records"] > 0
    }
    merge_allowed = False
    merge_block_reason = "Merge is disabled in 0.9.4-dev.1"

    return {
        "current_entity_id": current_entity_id,
        "event_count": len(events),
        "windows": window_counts,
        "unknown_intervals": unknown_intervals,
        "gap_checks": monitoring_gap_checks(
            events[-1]["registry_entry_id"], unknown_intervals, events[-1].get("monitoring_windows", []),
        ),
        "source_records": source_records,
        "unknown_target_records": unknown_target_records,
        "source_measurements": source_measurements,
        "unknown_target_measurements": unknown_target_measurements,
        "ready_windows": ready_windows,
        "no_source_windows": no_source_windows,
        "conflict_windows": conflict_windows,
        "source_units": sorted(source_units),
        "target_units": sorted(target_units),
        "current_unit": current_unit,
        "current_unit_known": current_unit_known,
        "merge_allowed": merge_allowed,
        "merge_block_reason": merge_block_reason,
        "duration_seconds": time.monotonic() - started,
    }

def _classify(result: AnalysisResult) -> str:
    """Classify the complete current timeline."""
    if result["unknown_target_records"] > 0:
        return STATUS_CONFLICT
    if result["source_records"] == 0:
        return STATUS_NO_SOURCE
    return STATUS_READY


async def _async_process_deletion_request(
    hass: HomeAssistant,
    entry: ConfigEntry,
    timeline: EntityTimeline,
    journal: ProcessingJournal,
    trace: TraceLog,
    backend: HistoryBackend,
    request: DeletionRequest,
) -> None:
    """Run a Repair decision on the same worker as migration writes."""
    event_id = request["event_id"]
    decision = request["decision"]
    label = f"event={event_id} decision={decision}"
    await trace.async_write(f"DELETION DECISION START {label}")
    event: TimelineEvent | None = None
    try:
        candidate = timeline.lifecycle_events_through(
            request["registry_entry_id"], event_id
        )[-1]
        if candidate["event_type"] != "delete":
            raise ValueError("Deletion request does not reference a delete event")
        event = candidate
        if decision == "delete":
            await _async_run_write(
                hass, delete_deletion_history, backend, event, request["approved"], request["operation_id"]
            )
        else:
            await _async_run_write(hass, keep_deletion_history, backend, event, request["operation_id"])
    except DeletionPlanChanged as err:
        await journal.async_finish_deletion_request(request, "review")
        await trace.async_write(f"DELETION DECISION REVIEW {label} reason={err}")
    except Exception:  # noqa: BLE001
        await journal.async_finish_deletion_request(request, "failed")
        _LOGGER.exception("Deletion decision failed for %s", event_id)
        await trace.async_write(f"DELETION DECISION FAILED {label}")
    else:
        await journal.async_finish_deletion_request(request)
        async_remove_deletion_issue(hass, event)
        await trace.async_write(f"DELETION DECISION DONE {label}")
        return

    if decision == "delete" and event is not None and entry.options.get(
        CONF_CREATE_DELETION_REPAIR, DEFAULT_CREATE_DELETION_REPAIR
    ):
        async_create_deletion_issue(hass, entry, event)


def _claimed_job_current(hass, timeline, journal, job, status: str) -> bool:
    """Revalidate a detached claim after waiting for another operation."""
    registry_id = job["registry_entry_id"]
    revision = job["timeline_event_id"]
    return (
        timeline.latest_rename_revision(registry_id) == revision
        and _registry_target_is_current(hass, registry_id, job["new_entity_id"])
        and any(item["timeline_event_id"] == revision and item["status"] == status
                for item in journal.current_entries(timeline))
    )


async def _async_process_claimed_write(
    hass, timeline, journal, trace, backend, job, processor, action: str
) -> None:
    async with async_history_operation(
        hass, trace, f"source=Worker action={action} revision={job['timeline_event_id']}"
    ):
        if not timeline.monitoring_healthy:
            await journal.async_mark_write_failed(job["timeline_event_id"], "Monitoring coverage interrupted")
            return
        if not _claimed_job_current(hass, timeline, journal, job, STATUS_MIGRATING):
            await journal.async_mark_superseded(job["timeline_event_id"])
            return
        await processor(hass, timeline, journal, trace, backend, job)


async def _async_process_analysis(
    hass: HomeAssistant,
    entry: ConfigEntry,
    timeline: EntityTimeline,
    journal: ProcessingJournal,
    trace: TraceLog,
    backend: HistoryBackend,
    job,
) -> None:
    """Analyze one claimed revision while holding the shared history lock."""
    registry_entry_id = job["registry_entry_id"]
    revision = job["timeline_event_id"]
    # A claim can become obsolete while waiting for the history lock.
    if not timeline.monitoring_healthy:
        await journal.async_mark_failed(revision, "Monitoring coverage interrupted")
        return
    if not _claimed_job_current(hass, timeline, journal, job, STATUS_ANALYZING):
        await journal.async_mark_superseded(revision)
        return

    try:
        events = timeline.lifecycle_events_through(registry_entry_id, revision)
    except KeyError as err:
        error = f"{type(err).__name__}: {err}"
        await journal.async_mark_failed(revision, error)
        await trace.async_write(
            "TIMELINE FAILED "
            f"registry={registry_entry_id} "
            f"revision={revision} "
            f"error={error}"
        )
        return

    latest = events[-1]
    current_state = hass.states.get(latest["entity_id"])
    current_unit_known = current_state is not None
    current_unit_value = (
        current_state.attributes.get("unit_of_measurement")
        if current_state is not None
        else None
    )
    current_unit = (
        current_unit_value
        if isinstance(current_unit_value, str) and current_unit_value
        else None
    )
    await trace.async_write(
        "TIMELINE START "
        f"registry={registry_entry_id} "
        f"revision={revision} "
        f"attempt={job['attempts']} "
        f"events={len(events)} "
        f"event_types={','.join(str(item.get('event_type', 'rename')) for item in events)} "
        f"current={latest['entity_id']} "
        f"backend={backend.backend_type} "
        f"target={backend.target_name}"
    )

    try:
        ledger_entries = await _async_run_write(
            hass,
            ensure_ledger,
            backend,
            registry_entry_id,
            events,
            journal.entries(),
        )
        await trace.async_write(
            "LEDGER READY "
            f"registry={registry_entry_id} entries={len(ledger_entries)}"
        )
        result = await hass.async_add_executor_job(
            _run_analysis,
            backend,
            events,
            ledger_entries,
            current_unit,
            current_unit_known,
        )
    except TimelineError as err:
        error = f"{type(err).__name__}: {err}"
        await journal.async_mark_failed(revision, error)
        _LOGGER.error(
            "Timeline analysis failed permanently for registry %s: %s",
            registry_entry_id,
            error,
        )
        await trace.async_write(
            "TIMELINE FAILED "
            f"registry={registry_entry_id} "
            f"revision={revision} "
            f"error={error}"
        )
        async_sync_conflict_issues(hass, entry, journal, timeline)
        return
    except Exception as err:  # noqa: BLE001
        # Backend/network/query failures are transient. Keep the same
        # immutable revision and retry it with bounded exponential backoff.
        error = f"{type(err).__name__}: {err}"
        delay, retry_at = await journal.async_mark_retry(revision, error)
        _LOGGER.warning(
            "History backend analysis will retry for registry %s: %s",
            registry_entry_id,
            error,
        )
        await trace.async_write(
            "TIMELINE RETRY "
            f"registry={registry_entry_id} "
            f"revision={revision} "
            f"attempt={job['attempts']} "
            f"retry_in={delay}s "
            f"next_retry={retry_at} "
            f"error={error}"
        )
        return

    # A rename may have arrived during backend queries. The old result
    # remains useful audit history only; it must not become current state.
    if timeline.latest_rename_revision(registry_entry_id) != revision:
        await journal.async_mark_superseded(revision)
        await trace.async_write(
            "TIMELINE STALE "
            f"registry={registry_entry_id} "
            f"revision={revision} "
            "journal=superseded"
        )
        return

    for interval in result["unknown_intervals"]:
        await trace.async_write(
            "UNKNOWN WINDOW "
            f"registry={registry_entry_id} entity={interval['entity_id']} "
            f"start={interval['start']} stop={interval['stop']} action=deferred"
        )

    for window in result["windows"]:
        await trace.async_write(
            "WINDOW "
            f"registry={registry_entry_id} "
            f"logical={window['logical_entity_id']} "
            f"source={window['entity_id']} "
            f"target={result['current_entity_id']} "
            f"start={window['start']} "
            f"stop={window['stop']} "
            f"source_records={window['source_records']} "
            f"unknown_target_records={window['unknown_target_records']} "
            f"source_measurements={window['source_measurements']} "
            f"unknown_target_measurements={window['unknown_target_measurements']} "
            f"source_units={','.join(window['source_units']) or '-'} "
            f"target_units={','.join(window['target_units']) or '-'}"
        )

    status = _classify(result)
    saved = await journal.async_finish(
        revision,
        status=status,
        analyzed_at=datetime.now(UTC).isoformat(),
        duration_seconds=result["duration_seconds"],
        window_count=len(result["windows"]),
        ready_windows=result["ready_windows"],
        no_source_windows=result["no_source_windows"],
        conflict_windows=result["conflict_windows"],
        source_records=result["source_records"],
        unknown_target_records=result["unknown_target_records"],
        source_measurements=result["source_measurements"],
        unknown_target_measurements=result["unknown_target_measurements"],
        source_units=result["source_units"],
        target_units=result["target_units"],
        current_unit=result["current_unit"],
        current_unit_known=result["current_unit_known"],
        merge_allowed=result["merge_allowed"],
        merge_block_reason=result["merge_block_reason"],
        windows=result["windows"],
        unknown_intervals=result["unknown_intervals"],
        gap_checks=result["gap_checks"],
    )

    if not saved:
        await trace.async_write(
            "TIMELINE STALE "
            f"registry={registry_entry_id} "
            f"revision={revision} "
            "journal=superseded-during-save"
        )
        return

    await trace.async_write(
        "TIMELINE DONE "
        f"registry={registry_entry_id} "
        f"revision={revision} "
        f"current={result['current_entity_id']} "
        f"result={status} "
        f"windows={len(result['windows'])} "
        f"ready_windows={result['ready_windows']} "
        f"no_source_windows={result['no_source_windows']} "
        f"conflict_windows={result['conflict_windows']} "
        f"source_records={result['source_records']} "
        f"unknown_target_records={result['unknown_target_records']} "
        f"source_measurements={result['source_measurements']} "
        f"unknown_target_measurements={result['unknown_target_measurements']} "
        f"source_units={','.join(result['source_units']) or '-'} "
        f"target_units={','.join(result['target_units']) or '-'} "
        f"current_unit={result['current_unit'] or '-'} "
        f"current_unit_known={result['current_unit_known']} "
        f"merge_allowed={result['merge_allowed']} "
        f"duration={result['duration_seconds']:.3f}s"
    )

    async_sync_conflict_issues(hass, entry, journal, timeline)


async def async_worker(
    hass: HomeAssistant,
    entry: ConfigEntry,
    timeline: EntityTimeline,
    journal: ProcessingJournal,
    backend: HistoryBackend,
    trace: TraceLog | None = None,
) -> None:
    """Sequentially analyze timelines and migrate ready history."""
    # An executor write can outlive cancellation. Keep the lock across entry
    # reloads until the old worker has drained any in-flight mutation.
    lock = hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())
    async with lock:
        await _async_worker(hass, entry, timeline, journal, backend, trace)


async def _async_worker(
    hass: HomeAssistant,
    entry: ConfigEntry,
    timeline: EntityTimeline,
    journal: ProcessingJournal,
    backend: HistoryBackend,
    trace: TraceLog | None,
) -> None:
    trace_file_enabled = bool(
        entry.options.get(CONF_TRACE_LOG_ENABLED, DEFAULT_TRACE_LOG_ENABLED)
    )
    if trace is None:
        trace = TraceLog(hass, write_file=trace_file_enabled)

    await trace.async_write(
        "*** WORKER START *** "
        f"version={VERSION} "
        f"backend={backend.backend_type} "
        f"target={backend.target_name} "
        f"poll={WORKER_POLL_INTERVAL}s "
        f"inter_job_delay={INTER_JOB_DELAY}s "
        f"query_timeout={MIGRATION_TIMEOUT}s "
        f"write_enabled={backend.write_enabled} "
        f"trace_file={trace_file_enabled} "
        "mode=entity-registry-timeline-restore-journal-ledger-repair-write",
        module="EHM",
    )

    try:
        while True:
            if not timeline.monitoring_healthy or timeline.monitoring_closing:
                await asyncio.sleep(WORKER_POLL_INTERVAL)
                continue
            settling_delay = int(
                entry.options.get(
                    CONF_MIGRATION_DELAY,
                    DEFAULT_MIGRATION_DELAY,
                )
            )

            if backend.write_enabled:
                custom_job = await journal.async_claim_custom_target_for_write(timeline)
                if custom_job is not None:
                    await _async_process_claimed_write(
                        hass, timeline, journal, trace, backend, custom_job,
                        _async_process_custom_target_write, "archive",
                    )
                    async_sync_conflict_issues(hass, entry, journal, timeline)
                    await asyncio.sleep(INTER_JOB_DELAY)
                    continue

                delete_job = await journal.async_claim_delete_for_write(timeline)
                if delete_job is not None:
                    await _async_process_claimed_write(
                        hass, timeline, journal, trace, backend, delete_job,
                        _async_process_delete_write, "conflict_delete",
                    )
                    async_sync_conflict_issues(hass, entry, journal, timeline)
                    await asyncio.sleep(INTER_JOB_DELAY)
                    continue

                merge_job = await journal.async_claim_merge_for_write(timeline)
                if merge_job is not None:
                    await _async_process_claimed_write(
                        hass, timeline, journal, trace, backend, merge_job,
                        _async_process_merge_write, "merge",
                    )
                    async_sync_conflict_issues(hass, entry, journal, timeline)
                    await asyncio.sleep(INTER_JOB_DELAY)
                    continue

                write_job = await journal.async_claim_ready_for_write(timeline)
                if write_job is not None:
                    await _async_process_claimed_write(
                        hass, timeline, journal, trace, backend, write_job,
                        _async_process_ready_write, "ready",
                    )
                    async_sync_conflict_issues(hass, entry, journal, timeline)
                    await asyncio.sleep(INTER_JOB_DELAY)
                    continue

            # Finish any persisted migration write first so a Repair checks
            # the final physical location after migration recovery.
            deletion_request = journal.next_deletion_request(backend.storage_identity)
            if deletion_request is not None:
                async with async_history_operation(
                    hass, trace,
                    f"source=Worker action=deletion_decision event={deletion_request['event_id']}",
                ):
                    request = journal.deletion_request(
                        backend.storage_identity, deletion_request["event_id"]
                    )
                    if (timeline.monitoring_healthy and not timeline.monitoring_closing
                            and request is not None and request["status"] == "queued"):
                        await _async_process_deletion_request(
                            hass, entry, timeline, journal, trace, backend, request
                        )
                await asyncio.sleep(INTER_JOB_DELAY)
                continue

            job = await journal.async_claim_next(settling_delay, timeline)

            if job is None:
                await asyncio.sleep(WORKER_POLL_INTERVAL)
                continue

            async with async_history_operation(
                hass, trace, f"source=Worker action=analysis revision={job['timeline_event_id']}"
            ):
                await _async_process_analysis(hass, entry, timeline, journal, trace, backend, job)
            await asyncio.sleep(INTER_JOB_DELAY)
    finally:
        await trace.async_write(
            "*** WORKER STOP *** "
            f"version={VERSION} backend={backend.backend_type} target={backend.target_name}",
            module="EHM",
        )
