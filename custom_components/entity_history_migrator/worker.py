"""Execute and verify admitted Journal history operations."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .backends.base import HistoryBackend
from .const import (
    CONF_CREATE_DELETION_REPAIR,
    CONF_TRACE_LOG_ENABLED,
    DEFAULT_CREATE_DELETION_REPAIR,
    DEFAULT_TRACE_LOG_ENABLED,
    DOMAIN,
    E2E_POLL_INTERVAL,
    INTER_JOB_DELAY,
    MIGRATION_TIMEOUT,
    VERSION,
    WORKER_POLL_INTERVAL,
)
from .enums import JournalStatus as Status, RepairDecision, WorkerInstruction
from .migrator.journal import DeletionRequest, JournalEntry, ProcessingJournal
from .migrator.ownership import (
    OwnershipInterval, OwnershipTimelineError, derive_ownership_intervals,
)
from .migrator.ledger import (
    append_segment_state, delete_deletion_history, keep_deletion_history,
    latest_segment_states, assert_exclusive_scope, append_operation_marker,
    DeletionPlanChanged, deletion_decision_state,
)
from .migrator.timeline import EntityTimeline, TimelineEvent
from .migrator.repairs import (
    async_create_deletion_issue, async_remove_deletion_issue, async_sync_conflict_issues,
)
from .helpers import (
    async_history_operation, async_run_write as _async_run_write,
    claimed_job_current as _claimed_job_current,
    registry_target_is_current as _registry_target_is_current,
)
from .trace import TraceLog

_LOGGER = logging.getLogger(f"{__package__}.engine.worker")

class WriteVerificationError(Exception):
    """A copy/delete verification step did not match the expected counts."""


def _derive_intervals(
    events: tuple[TimelineEvent, ...],
) -> tuple[str, list[OwnershipInterval]]:
    """Derive proven ownership intervals from rename/delete/restore facts."""
    current_entity_id, intervals = derive_ownership_intervals(events)
    if current_entity_id is None:
        raise OwnershipTimelineError("Timeline ends while the registry entry is deleted")
    return current_entity_id, intervals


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
                                       operation: WorkerInstruction | str) -> None:
    """Execute the existing resolution policy with whole-segment write evidence.

    Counts are the existing backend verification mechanism, not proof of
    exact point content. Missing recovery evidence must stop further writes.
    """
    owner, revision = job["registry_entry_id"], job["timeline_event_id"]
    operation_id, target = job["operation_id"], job["new_entity_id"]
    archive = job.get("custom_target_entity_id") if operation == WorkerInstruction.ARCHIVE_AND_MIGRATE else None
    expected_source = int(job.get("write_expected_records", 0))
    expected_conflict = int(job.get("write_expected_target_records", 0))

    def require_current():
        if (not journal.healthy or timeline.current_rename_revision(owner) != revision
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
        if operation == WorkerInstruction.MERGE:
            raise WriteVerificationError("Merge is disabled in this development build")
        if operation not in (
            WorkerInstruction.MIGRATE,
            WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE,
            WorkerInstruction.ARCHIVE_AND_MIGRATE,
        ):
            raise WriteVerificationError("Unsupported segment operation")
        operation = WorkerInstruction(operation)
        if operation == WorkerInstruction.ARCHIVE_AND_MIGRATE and (not archive or archive == target):
            raise WriteVerificationError("Invalid archive alias")
        require_current()
        current, intervals = _derive_intervals(timeline.lifecycle_events_through(owner, revision))
        if current != target:
            raise WriteVerificationError("Persisted target changed")
        plan = await _async_build_write_plan(hass, backend, job, target, intervals)
        if (not plan or sum(w["source_records"] for w in plan) != expected_source
                or sum(w["unknown_target_records"] for w in plan) != expected_conflict):
            raise WriteVerificationError("Persisted plan totals changed")
        if operation == WorkerInstruction.MIGRATE and expected_conflict:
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
                await _async_run_write(hass, lambda: append_segment_state(
                    backend, registry_entry_id="unknown", timeline_event_id=revision,
                    operation_id=operation_id, logical_entity_id=target,
                    physical_entity_id=archive if archive else target, start=start, stop=stop,
                    record_count=conflict if archive else 0,
                    segment_id=target_sid, segment_revision=1,
                    segment_state="archived" if archive else "deleted"))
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


async def async_execute_claimed_write(
    hass: HomeAssistant, timeline: EntityTimeline, journal: ProcessingJournal,
    trace: TraceLog, backend: HistoryBackend, job: JournalEntry, action: str,
) -> None:
    """Revalidate and execute a persisted, claimed Journal write."""
    async with async_history_operation(
        hass, trace, f"source=Worker action={action} revision={job['timeline_event_id']}"
    ):
        if timeline.monitoring_closing:
            return  # Keep the durable claim for restart reconciliation.
        if not timeline.monitoring_healthy:
            await journal.async_mark_write_failed(job["timeline_event_id"], "Monitoring coverage interrupted")
            return
        if not _claimed_job_current(hass, timeline, journal, job, Status.MIGRATING):
            await journal.async_mark_superseded(job["timeline_event_id"])
            return
        await _async_process_segment_write(
            hass, timeline, journal, trace, backend, job, job["write_operation"]
        )


async def async_execute_deletion(
    hass: HomeAssistant, backend: HistoryBackend, event: TimelineEvent,
    request: DeletionRequest, instruction: WorkerInstruction,
) -> None:
    """Execute the admitted instruction under the caller's history lock."""
    if (instruction == WorkerInstruction.DELETE_HISTORY
            and request["decision"] == RepairDecision.DELETE):
        await _async_run_write(
            hass, delete_deletion_history, backend, event, request["approved"], request["operation_id"]
        )
    elif (instruction == WorkerInstruction.KEEP_HISTORY
            and request["decision"] == RepairDecision.KEEP):
        await _async_run_write(hass, keep_deletion_history, backend, event, request["operation_id"])
    else:
        raise WriteVerificationError("Unsupported or mismatched deletion instruction")


async def _async_process_deletion_request(
    hass: HomeAssistant, entry: ConfigEntry, timeline: EntityTimeline,
    journal: ProcessingJournal, backend: HistoryBackend, trace: TraceLog,
    request: DeletionRequest,
) -> None:
    """Execute a persisted Repair decision under the shared history lock."""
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
        if decision == RepairDecision.DELETE:
            instruction = WorkerInstruction.DELETE_HISTORY
        elif decision == RepairDecision.KEEP:
            instruction = WorkerInstruction.KEEP_HISTORY
        else:
            raise ValueError(f"Unsupported deletion decision: {decision!r}")
        await async_execute_deletion(hass, backend, event, request, instruction)
    except DeletionPlanChanged as err:
        # Only an unstarted approval can be discarded for a fresh review.
        # The shared history lock is held; any recorded operation evidence
        # keeps the original approval immutable for recovery.
        unstarted = False
        if event is not None:
            try:
                evidence = await hass.async_add_executor_job(
                    backend.list_ledger_entries_by_operation, request["operation_id"])
                state = await hass.async_add_executor_job(deletion_decision_state, backend, event)
                unstarted = not evidence and state is None
            except Exception:
                _LOGGER.exception("Could not establish whether the deletion approval started")
        await journal.async_finish_deletion_request(request, None if unstarted else "review")
        await trace.async_write(f"DELETION DECISION REVIEW {label} unstarted={unstarted} reason={err}")
        if unstarted and timeline.restoration_for_deletion(event) is not None:
            async_remove_deletion_issue(hass, event)
            return
    except Exception:  # noqa: BLE001
        await journal.async_finish_deletion_request(request, "failed")
        _LOGGER.exception("Deletion decision failed for %s", event_id)
        await trace.async_write(f"DELETION DECISION FAILED {label}")
    else:
        await journal.async_finish_deletion_request(request)
        async_remove_deletion_issue(hass, event)
        await trace.async_write(f"DELETION DECISION DONE {label}")
        return

    if event is not None and entry.options.get(
        CONF_CREATE_DELETION_REPAIR, DEFAULT_CREATE_DELETION_REPAIR
    ):
        async_create_deletion_issue(hass, entry, event)


async def async_worker(
    hass: HomeAssistant, entry: ConfigEntry, timeline: EntityTimeline,
    journal: ProcessingJournal, backend: HistoryBackend, trace: TraceLog | None = None,
) -> None:
    """Process approved Journal operations independently of analysis."""
    lock = hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())
    async with lock:
        await _async_worker(hass, entry, timeline, journal, backend, trace)


async def _async_worker(
    hass: HomeAssistant, entry: ConfigEntry, timeline: EntityTimeline,
    journal: ProcessingJournal, backend: HistoryBackend, trace: TraceLog | None,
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
        "mode=approved-journal-ledger-repair-write",
        module="EHM",
    )

    try:
        while True:
            if not journal.healthy:
                raise RuntimeError("Journal storage failed; reload EHM before further work")
            if not timeline.monitoring_healthy or timeline.monitoring_closing:
                await asyncio.sleep(WORKER_POLL_INTERVAL)
                continue
            if backend.write_enabled:
                # Preserve the existing priority within the independent Worker.
                write_job = None
                for claim, action in (
                    (journal.async_claim_custom_target_for_write, "archive"),
                    (journal.async_claim_delete_for_write, "conflict_delete"),
                    (journal.async_claim_ready_for_write, "ready"),
                ):
                    write_job = await claim(timeline)
                    if write_job is not None:
                        await async_execute_claimed_write(
                            hass, timeline, journal, trace, backend, write_job, action,
                        )
                        break
                if write_job is not None:
                    async_sync_conflict_issues(hass, entry, journal, timeline)
                    await asyncio.sleep(
                        E2E_POLL_INTERVAL if write_job["registry_entry_id"] in (journal.diagnostic_delays or {})
                        else INTER_JOB_DELAY
                    )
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
                            hass, entry, timeline, journal, backend, trace, request,
                        )
                await asyncio.sleep(
                    E2E_POLL_INTERVAL if deletion_request["registry_entry_id"] in (journal.diagnostic_delays or {})
                    else INTER_JOB_DELAY
                )
                continue

            await asyncio.sleep(
                E2E_POLL_INTERVAL if journal.diagnostic_delays is not None else WORKER_POLL_INTERVAL
            )
    except Exception:
        _LOGGER.exception("Worker stopped after an unhandled processing error; reload EHM")
        timeline.monitoring_healthy = False
        raise
    finally:
        await trace.async_write(
            "*** WORKER STOP *** "
            f"version={VERSION} backend={backend.backend_type} target={backend.target_name}",
            module="EHM",
        )
