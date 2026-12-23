"""Migrator lifecycle response, analysis and Journal coordination."""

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
    CONF_MIGRATION_DELAY, DEFAULT_MIGRATION_DELAY,
    DOMAIN, E2E_POLL_INTERVAL, INTER_JOB_DELAY, STATUS_ANALYZING,
    STATUS_CONFLICT, STATUS_NO_SOURCE, STATUS_READY, VERSION, WORKER_POLL_INTERVAL,
)
from ..helpers import (
    async_history_operation, async_run_write as _async_run_write,
    claimed_job_current as _claimed_job_current,
)
from ..enums import RepairDecision
from ..trace import TraceLog
from .journal import JournalEntry, ProcessingJournal
from .ledger import (
    LedgerRecoveryRequired, completed_deletion_ids,
    ensure_deletion_history_ledger, ensure_ledger,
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

    async def _async_process_request(self, job: JournalEntry) -> None:
        """Dispatch a claimed request inside the shared history lock."""
        event = self._timeline.event_by_id(job["timeline_event_id"])
        kind = event["event_type"]
        if kind == "rename":
            await self._async_process_analysis(job)
            return
        if kind == "delete":
            await self._async_process_delete(event)
        elif kind == "restore":
            lifecycle = self._timeline.lifecycle_events_through(event["registry_entry_id"], event["id"])
            await self._async_resolve_restoration(lifecycle[-2])
        elif kind != "create":
            raise ValueError(f"Unexpected lifecycle request: {kind}")
        # Create needs no further work. A handled Delete is not an approval.
        await self._journal.async_mark_handled({event["id"]})

    async def _async_process_delete(self, event: TimelineEvent) -> None:
        """Record ownership evidence and offer the existing optional Repair."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend = self._timeline, self._journal, self._backend
        create_deletion_repair = self._create_deletion_repair
        registry_entry_id = event["registry_entry_id"]
        current_entity_id = event["entity_id"]
        timeline_event = event
        async_sync_conflict_issues(hass, entry, journal, timeline)
        deletion_summary = None
        try:
            lifecycle_events = timeline.lifecycle_events_through(registry_entry_id, timeline_event["id"])
            deletion_summary = await _async_run_write(
                hass, ensure_deletion_history_ledger, backend, timeline_event,
                lifecycle_events, journal.entries(),
            )
        except Exception as err:  # noqa: BLE001
            await journal.async_mark_failed(event["id"], f"{type(err).__name__}: {err}")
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

    def blocking_reason(self, registry_changes_in_progress: int) -> str | None:
        """Return the existing read-only Orphanic scan gate."""
        if not self._timeline.monitoring_healthy:
            return "Monitoring coverage is unreliable; reload Entity History Migrator"
        if registry_changes_in_progress or self._journal.has_pending_lifecycle(self._timeline):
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
        handled = {event["id"] for event in timeline.entries()
                   if event["event_type"] in {"create", "delete", "restore"}}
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
            except Exception as err:  # noqa: BLE001
                handled.discard(deletion_event["id"])
                await journal.async_mark_failed(deletion_event["id"], f"{type(err).__name__}: {err}")
                _REGISTRY_LOGGER.warning(
                    "Could not reconcile deletion metadata or Repair for %s; it "
                    "will be retried on the next integration restart",
                    deletion_event.get("entity_id", "unknown"),
                    exc_info=True,
                )
                if create_deletion_repair and not restored_closed:
                    async_create_deletion_issue(hass, entry, deletion_event)

        # Before buffered events are released, the startup sweep above covers
        # every existing deletion and its paired restore. Create is a no-op.
        # Do not replay old decisions or create a second Repair for these rows.
        await journal.async_mark_handled(handled, startup=True)

    async def async_run(self) -> None:
        """Run the analysis loop under its reload-stable lifetime lock."""
        lock = self._hass.data.setdefault(f"{DOMAIN}.manager_lock", asyncio.Lock())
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
        if timeline.current_rename_revision(registry_entry_id) != revision:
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
        """Process lifecycle requests under the shared lock. Worker executes approved writes."""
        hass, entry = self._hass, self._entry
        timeline, journal, backend, trace = self._timeline, self._journal, self._backend, self._trace
        try:
            await trace.async_write(f"*** MANAGER START *** version={VERSION}", module="EHM")
            while True:
                if not journal.healthy:
                    raise RuntimeError("Journal storage failed; reload EHM before further work")
                if not timeline.monitoring_healthy or timeline.monitoring_closing:
                    await asyncio.sleep(WORKER_POLL_INTERVAL)
                    continue
                settling_delay = int(entry.options.get(CONF_MIGRATION_DELAY, DEFAULT_MIGRATION_DELAY))
                job = None
                # Check execution priority under the same lock as history analysis.
                # A claim published while analysis is running must still revalidate.
                async with async_history_operation(hass, trace, "source=Manager action=analysis_admission"):
                    if (journal.healthy and timeline.monitoring_healthy
                            and not timeline.monitoring_closing
                            and not journal.has_write_work(timeline, backend.write_enabled, backend.storage_identity)):
                        job = await journal.async_claim_next(settling_delay, timeline)
                        if job is not None and not timeline.monitoring_closing:
                            await self._async_process_request(job)
                test_delays = journal.diagnostic_delays
                if job is not None:
                    # Do not shorten the inter-job delay of ordinary entities.
                    pause = (E2E_POLL_INTERVAL if job["registry_entry_id"] in (test_delays or {})
                             else INTER_JOB_DELAY)
                else:
                    pause = E2E_POLL_INTERVAL if test_delays is not None else WORKER_POLL_INTERVAL
                await asyncio.sleep(pause)
        except Exception:
            _LOGGER.exception("Manager stopped after an unhandled processing error; reload EHM")
            timeline.monitoring_healthy = False
            raise
        finally:
            await trace.async_write(f"*** MANAGER STOP *** version={VERSION}", module="EHM")
