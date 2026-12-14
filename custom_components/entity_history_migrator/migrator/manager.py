"""Migrator lifecycle response, analysis and sequential Journal coordination."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import time
from typing import TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..backends.base import HistoryBackend, LedgerEntry
from ..const import (
    CONF_CREATE_DELETION_REPAIR, CONF_MIGRATION_DELAY, CONF_TRACE_LOG_ENABLED,
    DEFAULT_CREATE_DELETION_REPAIR, DEFAULT_MIGRATION_DELAY, DEFAULT_TRACE_LOG_ENABLED,
    DOMAIN, INTER_JOB_DELAY, MIGRATION_TIMEOUT, STATUS_ANALYZING,
    STATUS_CONFLICT, STATUS_NO_SOURCE, STATUS_READY, VERSION, WORKER_POLL_INTERVAL,
)
from ..helpers import (
    async_history_operation, async_run_write as _async_run_write,
    claimed_job_current as _claimed_job_current,
)
from ..enums import RepairDecision, WorkerInstruction
from ..trace import TraceLog
from ..worker import async_execute_claimed_write, async_execute_deletion
from .journal import DeletionRequest, JournalEntry, ProcessingJournal
from .ledger import (
    DeletionPlanChanged, LedgerRecoveryRequired, completed_deletion_ids,
    deletion_decision_state, ensure_deletion_history_ledger, ensure_ledger,
    has_deletion_decision, owner_interval_states,
)
from .ownership import GapCheck, OwnershipTimelineError, derive_interval_coverage, monitoring_gap_checks
from .repairs import (
    async_close_restored_deletion, async_create_deletion_issue,
    async_remove_deletion_issue, async_sync_conflict_issues,
)
from .status import blocking_reason
from .timeline import EntityTimeline, TimelineEvent

# Separate Manager diagnostics from physical Worker execution.
_LOGGER = logging.getLogger(f"{__package__.rpartition('.')[0]}.engine.manager")
_REGISTRY_LOGGER = logging.getLogger(__package__.rpartition(".")[0])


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
    duration_seconds: float


class MigratorManager:
    """Coordinate Migrator work without owning additional persistent state."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        timeline: EntityTimeline,
        journal: ProcessingJournal,
        backend: HistoryBackend,
        trace: TraceLog,
        *,
        create_deletion_repair: bool,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._timeline = timeline
        self._journal = journal
        self._backend = backend
        self._trace = trace
        self._create_deletion_repair = create_deletion_repair

    async def async_on_rename(self, event: TimelineEvent, *, reconciled: bool = False) -> None:
        """Register a recorded Rename and synchronize live conflict issues."""
        hass, entry = self._hass, self._entry
        timeline, journal, trace = self._timeline, self._journal, self._trace
        timeline_event = event
        await journal.async_register_rename_revision(timeline_event)
        if reconciled:
            return
        registry_entry_id = event["registry_entry_id"]
        previous_entity_id = event["previous_entity_id"]
        current_entity_id = event["entity_id"]
        await trace.async_write(
            "REGISTRY RENAME "
            f"registry={registry_entry_id} old={previous_entity_id} "
            f"new={current_entity_id} event={timeline_event['id']} "
            f"timestamp={timeline_event['event_timestamp']}"
        )

        async_sync_conflict_issues(hass, entry, journal, timeline)

        _REGISTRY_LOGGER.info(
            "Appended rename fact %s -> %s [registry entry %s, timeline event %s]",
            previous_entity_id,
            current_entity_id,
            registry_entry_id,
            timeline_event["id"],
        )

    async def async_on_delete(self, event: TimelineEvent, *, reconciled: bool = False) -> None:
        """Handle a durably recorded deletion, preserving setup and live paths."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
        create_deletion_repair = self._create_deletion_repair
        registry_entry_id = event["registry_entry_id"]
        current_entity_id = event["entity_id"]
        timeline_event = event
        # A deleted entity cannot remain an active migration target. Keep
        # completed audit rows intact, but close pending/conflict work.
        await journal.async_close_registry_entry(registry_entry_id)
        if reconciled:
            return
        async_sync_conflict_issues(hass, entry, journal, timeline)

        deletion_summary = None
        try:
            async with async_history_operation(
                hass, trace,
                f"source=Registry action=deletion_metadata event={timeline_event['id']}",
            ):
                # A callback waiting across reload must not write through an old backend.
                if hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("journal") is not journal:
                    return
                lifecycle_events = timeline.lifecycle_events_through(
                    registry_entry_id, timeline_event["id"]
                )
                deletion_summary = await _async_run_write(
                    hass, ensure_deletion_history_ledger, backend, timeline_event,
                    lifecycle_events, journal.entries(),
                )
        except Exception:  # noqa: BLE001
            _REGISTRY_LOGGER.warning(
                "Deletion of %s was recorded in the timeline but its "
                "database ownership metadata could not be reconciled",
                current_entity_id,
                exc_info=True,
            )
        else:
            _REGISTRY_LOGGER.info(
                "Recorded deletion of %s [registry entry %s, records=%s, intervals=%s]",
                current_entity_id,
                registry_entry_id,
                deletion_summary["record_count"] if deletion_summary else 0,
                deletion_summary["segments"] if deletion_summary else 0,
            )

        if create_deletion_repair and not await self._async_resolve_restoration(timeline_event):
            async_create_deletion_issue(
                hass, entry, timeline_event, deletion_summary
            )

    async def async_on_restore(self, event: TimelineEvent) -> None:
        """Apply the existing restoration policy to the preceding deletion."""
        lifecycle = self._timeline.lifecycle_events_through(
            event["registry_entry_id"], event["id"],
        )
        latest = lifecycle[-2]
        await self._async_resolve_restoration(latest)

    def blocking_reason(self, registry_changes_in_progress: int) -> str | None:
        """Return the existing read-only Orphanic scan gate."""
        if not self._timeline.monitoring_healthy:
            return "Monitoring coverage is unreliable; reload Entity History Migrator"
        if registry_changes_in_progress:
            return "Migrator is processing Entity Registry changes"
        return blocking_reason(
            self._hass, self._journal, self._timeline, self._backend.storage_identity,
        )

    async def _async_resolve_restoration(self, deletion: TimelineEvent) -> bool:
        """Apply the same restoration policy at startup and for live events."""
        hass = self._hass
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
        if not await async_close_restored_deletion(hass, journal, timeline, backend, deletion):
            return False
        restored = timeline.restoration_for_deletion(deletion)
        try:
            await trace.async_write(
                f"ENTITY RESTORATION registry={deletion['registry_entry_id']} "
                f"delete_event={deletion['id']} restore_event={restored['id']} "
                "deletion_repair=closed"
            )
        except Exception:  # noqa: BLE001
            _REGISTRY_LOGGER.exception("Could not write Entity Restoration trace")
        return True

    async def async_reconcile_deletions(self) -> None:
        """Reconcile existing deletion evidence and Repairs during setup."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
        create_deletion_repair = self._create_deletion_repair
        # Read positive completion evidence once per registry identity at startup.
        # Incomplete decisions, missing metadata and failed reads retain recovery.
        completed_by_registry: dict[str, set[str]] = {}
        for deletion_event in timeline.deletion_events():
            request = journal.deletion_request(
                backend.storage_identity, str(deletion_event["id"])
            )
            if (
                request is not None
                and request["decision"] == RepairDecision.DELETE
                and request["status"] == "queued"
            ):
                async_remove_deletion_issue(hass, deletion_event)
                continue
            if not create_deletion_repair:
                async_remove_deletion_issue(hass, deletion_event)
            restored_closed = False
            try:
                async with async_history_operation(
                    hass, trace, f"source=Startup action=deletion_metadata event={deletion_event['id']}"
                ):
                    registry_id = str(deletion_event["registry_entry_id"])
                    event_id = str(deletion_event["id"])
                    if request is None:
                        if registry_id not in completed_by_registry:
                            try:
                                entries = await hass.async_add_executor_job(
                                    backend.list_ledger_entries, registry_id
                                )
                            except Exception:  # noqa: BLE001
                                # No positive proof: use the original recovery path.
                                _REGISTRY_LOGGER.debug("Could not read startup completion evidence", exc_info=True)
                                completed_by_registry[registry_id] = set()
                            else:
                                completed_by_registry[registry_id] = completed_deletion_ids(entries)
                        if event_id in completed_by_registry[registry_id]:
                            async_remove_deletion_issue(hass, deletion_event)
                            continue
                    restored_closed = await self._async_resolve_restoration(deletion_event)
                    lifecycle_events = timeline.lifecycle_events_through(
                        registry_id,
                        str(deletion_event["id"]),
                    )
                    summary = await _async_run_write(
                        hass, ensure_deletion_history_ledger, backend, deletion_event,
                        lifecycle_events, journal.entries(),
                    )
                if create_deletion_repair and not restored_closed:
                    resolved = await hass.async_add_executor_job(
                        has_deletion_decision, backend, deletion_event
                    )
                    if resolved:
                        async_remove_deletion_issue(hass, deletion_event)
                    else:
                        async_create_deletion_issue(
                            hass, entry, deletion_event, summary
                        )
            except Exception:  # noqa: BLE001
                _REGISTRY_LOGGER.warning(
                    "Could not reconcile deletion metadata or Repair for %s; it "
                    "will be retried on the next integration restart",
                    deletion_event.get("entity_id", "unknown"),
                    exc_info=True,
                )
                if create_deletion_repair and not restored_closed:
                    async_create_deletion_issue(hass, entry, deletion_event)

    async def async_run(self) -> None:
        """Run the one existing processing loop under the reload-stable lock."""
        lock = self._hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())
        async with lock:
            await self._async_processing_loop()

    @staticmethod
    def _run_analysis(
        backend: HistoryBackend,
        events: tuple[TimelineEvent, ...],
        ledger_entries: list[LedgerEntry],
        current_unit: str | None,
        current_unit_known: bool,
    ) -> AnalysisResult:
        """Analyze one registry timeline using logical ownership + physical ledger state."""
        started = time.monotonic()
        current_entity_id, intervals, unknown_intervals = derive_interval_coverage(events)
        if current_entity_id is None:
            raise OwnershipTimelineError("Timeline ends while the registry entry is deleted")
        windows = [interval for interval in intervals if interval["stop"] is not None]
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
            "duration_seconds": time.monotonic() - started,
        }

    @staticmethod
    def _classify(result: AnalysisResult) -> str:
        """Classify the complete current timeline."""
        if result["unknown_target_records"] > 0:
            return STATUS_CONFLICT
        if result["source_records"] == 0:
            return STATUS_NO_SOURCE
        return STATUS_READY

    async def _async_process_deletion_request(self, request: DeletionRequest) -> None:
        """Coordinate a persisted Repair decision on the shared processing loop."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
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

    async def _async_process_analysis(self, job: JournalEntry) -> None:
        """Analyze one claimed revision while holding the shared history lock."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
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
                self._run_analysis,
                backend,
                events,
                ledger_entries,
                current_unit,
                current_unit_known,
            )
        except (OwnershipTimelineError, LedgerRecoveryRequired) as err:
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

        status = self._classify(result)
        saved = await journal.async_finish(
            revision,
            status=status,
            analyzed_at=datetime.now(UTC).isoformat(),
            result=result,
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

    async def _async_processing_loop(self) -> None:
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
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
                if not journal.healthy:
                    raise RuntimeError("Journal storage failed; reload EHM before further work")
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
                    # Preserve the existing priority without parallel dispatch paths.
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
                            await self._async_process_deletion_request(request)
                    await asyncio.sleep(INTER_JOB_DELAY)
                    continue

                job = await journal.async_claim_next(settling_delay, timeline)

                if job is None:
                    await asyncio.sleep(WORKER_POLL_INTERVAL)
                    continue

                async with async_history_operation(
                    hass, trace, f"source=Worker action=analysis revision={job['timeline_event_id']}"
                ):
                    await self._async_process_analysis(job)
                await asyncio.sleep(INTER_JOB_DELAY)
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
