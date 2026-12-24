"""Single integration-facing interface to Timeline facts and Journal requests."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal, TypedDict

from homeassistant.core import HomeAssistant

from ..enums import JournalStatus as Status
from . import eventor_storage as storage
from .journal import DeletionRequest, JournalEntry, ProcessingJournal
from .timeline import EntityTimeline, TimelineEvent

if TYPE_CHECKING:
    from .manager import AnalysisResult


class ProcessingRequest(TypedDict):
    """Detached lifecycle fact and its corresponding processing state."""
    event: TimelineEvent
    job: JournalEntry


class Eventor:
    """Coordinate two independent stores. Only publish requests for saved facts."""

    def __init__(self, timeline: EntityTimeline, journal: ProcessingJournal) -> None:
        self._timeline = timeline
        self._journal = journal
        self._counts: tuple[object, object, Counter, Counter] | None = None

    @classmethod
    async def async_load(cls, hass: HomeAssistant) -> Eventor:
        """Load both stores. Ledger identity must be verified before reconciliation."""
        timeline = EntityTimeline(hass)
        await timeline.async_load()
        journal = ProcessingJournal(hass)
        await journal.async_load()
        return cls(timeline, journal)

    async def async_reconcile(self) -> None:
        """Repair missing links in Timeline order using existing recovery rules."""
        await self._journal.async_reconcile(self._timeline)

    @property
    def healthy(self) -> bool:
        return self._journal.healthy

    @property
    def monitoring_healthy(self) -> bool:
        return self._timeline.monitoring_healthy

    @monitoring_healthy.setter
    def monitoring_healthy(self, value: bool) -> None:
        self._timeline.monitoring_healthy = value

    @property
    def monitoring_closing(self) -> bool:
        return self._timeline.monitoring_closing

    @monitoring_closing.setter
    def monitoring_closing(self, value: bool) -> None:
        self._timeline.monitoring_closing = value

    @property
    def diagnostic_delays(self) -> dict[str, int] | None:
        return self._journal.diagnostic_delays

    @diagnostic_delays.setter
    def diagnostic_delays(self, value: dict[str, int] | None) -> None:
        self._journal.diagnostic_delays = value

    # Registration is serialized by the Listener, including startup replay.
    async def _register(self, event: TimelineEvent) -> TimelineEvent:
        await self._journal.async_register_event(event)
        return event

    async def async_record_creation(
        self, registry_id: str, entity_id: str, timestamp: str,
    ) -> TimelineEvent | None:
        event = await self._timeline.async_record_creation(registry_id, entity_id, timestamp)
        return await self._register(event) if event is not None else None

    async def async_record_rename(
        self, registry_id: str, previous: str, entity_id: str, timestamp: str, *, boundary_estimated: bool = False,
    ) -> TimelineEvent:
        return await self._register(await self._timeline.async_append_rename(
            registry_id, previous, entity_id, timestamp, boundary_estimated=boundary_estimated,
        ))

    async def async_record_delete(
        self, registry_id: str, entity_id: str, timestamp: str, *, boundary_estimated: bool = False,
    ) -> TimelineEvent:
        return await self._register(await self._timeline.async_append_delete(
            registry_id, entity_id, timestamp, boundary_estimated=boundary_estimated,
        ))

    async def async_record_restore(
        self, registry_id: str, entity_id: str, timestamp: str, *, boundary_estimated: bool = False,
    ) -> TimelineEvent | None:
        event = await self._timeline.async_append_restore(
            registry_id, entity_id, timestamp, boundary_estimated=boundary_estimated,
        )
        return await self._register(event) if event is not None else None

    # Joined queries. No await between reading the two published snapshots.
    def _is_current(self, event_id: str, owner: str | None) -> bool:
        owner = owner or self._timeline.event_by_id(event_id)["registry_entry_id"]
        return self._timeline.current_rename_revision(owner) == event_id

    def current_entries(self) -> tuple[JournalEntry, ...]:
        ids = {key for key, owner, _ in self._journal.status_rows() if self._is_current(key, owner)}
        return self._journal.entries(ids)

    def claim_current(self, owner: str, revision: str, status: str) -> bool:
        return self._is_current(revision, owner) and any(
            key == revision and state == status and self._is_current(key, registry_id)
            for key, registry_id, state in self._journal.status_rows()
        )

    def has_pending_lifecycle(self) -> bool:
        return any(state in {Status.PENDING, Status.ANALYZING}
                   and self._timeline.event_by_id(key)["event_type"] != "rename"
                   for key, _, state in self._journal.status_rows())

    def status_counts(self) -> tuple[Counter, Counter]:
        """Invalidate on publication of either store, including a Timeline-only update."""
        versions = self._timeline.revision, self._journal.revision
        if self._counts is None or self._counts[:2] != versions:
            current, history = Counter(), Counter()
            for key, owner, status in self._journal.status_rows():
                history[status] += 1
                if self._is_current(key, owner):
                    current[status] += 1
            self._counts = (*versions, current, history)
        return self._counts[2].copy(), self._counts[3].copy()

    def summary(self) -> dict[str, int]:
        """Return HA diagnostic counters for current revisions only."""
        result = {
            "queued": 0,
            "ready": 0,
            "conflicts": 0,
            "approved": 0,
            "ignored": 0,
            "no_source": 0,
            "failed": 0,
        }

        for entry in self.current_entries():
            status = entry["status"]

            if status in {Status.PENDING, Status.ANALYZING, Status.MIGRATING, Status.RETRY, Status.CONFLICT}:
                result["queued"] += 1

            if status == Status.CONFLICT:
                result["conflicts"] += 1
            elif status == Status.READY:
                result["ready"] += int(entry.get("ready_windows", 0))
                result["no_source"] += int(entry.get("no_source_windows", 0))
            elif status in {
                Status.APPROVED_CUSTOM_TARGET,
                Status.APPROVED_DELETE,
                Status.APPROVED_MERGE,
            }:
                result["approved"] += 1
            elif status == Status.IGNORED:
                result["ignored"] += 1
            elif status == Status.NO_SOURCE:
                result["no_source"] += max(
                    1,
                    int(entry.get("no_source_windows", 0)),
                )
            elif status == Status.FAILED:
                result["failed"] += 1

        return result

    def current_conflicts(self) -> tuple[JournalEntry, ...]:
        """Return unresolved current conflict revisions."""
        return tuple(
            entry
            for entry in self.current_entries()
            if entry["status"] == Status.CONFLICT
        )

    # Timeline observations and monitoring never create Journal requests.
    async def async_record_baselines(self, identities: tuple[tuple[str, str], ...], timestamp: str) -> int:
        return await self._timeline.async_append_baselines(identities, timestamp)

    async def async_get_counts(self) -> dict[str, int]:
        lifecycle, monitoring = self._timeline.counts()
        return {"timeline_events": lifecycle, "monitoring_events": monitoring,
                "journal_revisions": self._journal.count()}

    async def async_is_empty(self) -> bool:
        """Test Timeline freshness independently of orphaned processing state."""
        return not any(self._timeline.counts())

    async def async_get_event_ids(self, kinds: set[str]) -> set[str]:
        return self._timeline.event_ids(kinds)

    def latest_event(self, registry_entry_id: str) -> TimelineEvent | None:
        return self._timeline.latest_event(registry_entry_id)

    async def async_get_latest_events(self) -> dict[str, TimelineEvent]:
        return self._timeline.latest_events()

    def lifecycle_events_through(
        self, registry_entry_id: str, timeline_event_id: str,
    ) -> tuple[TimelineEvent, ...]:
        return self._timeline.lifecycle_events_through(registry_entry_id, timeline_event_id)

    def event_by_id(self, event_id: str) -> TimelineEvent:
        return self._timeline.event_by_id(event_id)

    def known_entity_ids(self) -> set[str]:
        return self._timeline.known_entity_ids()

    def restoration_for_deletion(self, deletion: TimelineEvent) -> TimelineEvent | None:
        return self._timeline.restoration_for_deletion(deletion)

    def current_rename_revision(self, registry_entry_id: str) -> str | None:
        return self._timeline.current_rename_revision(registry_entry_id)

    def deletion_events(self) -> tuple[TimelineEvent, ...]:
        return self._timeline.deletion_events()

    def open_monitoring_session(self) -> dict | None:
        return self._timeline.open_monitoring_session()

    def last_session_fact(self, session_id: str, start: str) -> str:
        return self._timeline.last_session_fact(session_id, start)

    async def async_monitoring_start(self, session_id: str, timestamp: str) -> None:
        return await self._timeline.async_monitoring_start(session_id, timestamp)

    async def async_monitoring_stop(self, session_id: str, timestamp: str, *, recovered: bool) -> None:
        return await self._timeline.async_monitoring_stop(session_id, timestamp, recovered=recovered)

    # Keep state transitions and their checks together under the Journal lock.
    def has_processing_state(self) -> bool:
        return self._journal.has_processing_state()

    async def async_get_request(self, event_id: str) -> JournalEntry | None:
        rows = self._journal.entries({event_id})
        return rows[0] if rows else None

    async def async_get_entity_requests(self, registry_entry_id: str) -> tuple[JournalEntry, ...]:
        """Include history and pending rows that have no denormalized owner yet."""
        ids = self._timeline.event_ids({"create", "rename", "delete", "restore"}, registry_entry_id)
        return self._journal.entries(ids)

    async def async_get_active_requests(self) -> tuple[ProcessingRequest, ...]:
        """Keep Journal order. The Manager determines eligibility separately."""
        return tuple(ProcessingRequest(event=self.event_by_id(row["timeline_event_id"]), job=row)
                     for row in self._journal.active_entries())

    async def async_claim_next(self, settling_delay_seconds: int) -> JournalEntry | None:
        return await self._journal.async_claim_next(settling_delay_seconds, self._timeline)

    def has_write_work(self, write_enabled: bool, storage_identity: str) -> bool:
        return self._journal.has_write_work(self._timeline, write_enabled, storage_identity)

    async def async_claim_custom_target_for_write(self) -> JournalEntry | None:
        return await self._journal.async_claim_custom_target_for_write(self._timeline)

    async def async_claim_delete_for_write(self) -> JournalEntry | None:
        return await self._journal.async_claim_delete_for_write(self._timeline)

    async def async_claim_ready_for_write(self) -> JournalEntry | None:
        return await self._journal.async_claim_ready_for_write(self._timeline)

    async def async_mark_write_completed(self, timeline_event_id: str) -> bool:
        return await self._journal.async_mark_write_completed(timeline_event_id, self._timeline)

    async def async_mark_write_failed(self, timeline_event_id: str, error: str) -> None:
        return await self._journal.async_mark_write_failed(timeline_event_id, error)

    async def async_finish(
        self, timeline_event_id: str, *, status: str, analyzed_at: str, result: AnalysisResult,
    ) -> bool:
        return await self._journal.async_finish(timeline_event_id, status=status, analyzed_at=analyzed_at, result=result)

    async def async_mark_failed(self, timeline_event_id: str, error: str) -> None:
        return await self._journal.async_mark_failed(timeline_event_id, error)

    async def async_mark_retry(self, timeline_event_id: str, error: str) -> tuple[int, str]:
        return await self._journal.async_mark_retry(timeline_event_id, error)

    async def async_mark_superseded(self, timeline_event_id: str) -> None:
        return await self._journal.async_mark_superseded(timeline_event_id)

    async def async_mark_handled(self, event_ids: set[str], *, startup: bool = False) -> None:
        return await self._journal.async_mark_handled(event_ids, startup=startup)

    async def async_set_resolutions(
        self, timeline_event_ids: list[str], resolution: str, *, custom_target_entity_id: str | None = None,
    ) -> int:
        return await self._journal.async_set_resolutions(
            timeline_event_ids, resolution, self._timeline, custom_target_entity_id=custom_target_entity_id,
        )

    def deletion_request(self, storage_identity: str, event_id: str) -> DeletionRequest | None:
        return self._journal.deletion_request(storage_identity, event_id)

    def next_deletion_request(self, storage_identity: str) -> DeletionRequest | None:
        return self._journal.next_deletion_request(storage_identity)

    async def async_deletion_request_snapshot(
        self, storage_identity: str, event_id: str,
    ) -> DeletionRequest | None:
        return await self._journal.async_deletion_request_snapshot(storage_identity, event_id)

    async def async_enqueue_deletion_request(
        self, request: DeletionRequest, *, allow_new: Callable[[], bool] | None = None,
    ) -> bool:
        return await self._journal.async_enqueue_deletion_request(request, allow_new=allow_new)

    async def async_finish_deletion_request(
        self, request: DeletionRequest, status: Literal["review", "failed"] | None = None,
    ) -> None:
        return await self._journal.async_finish_deletion_request(request, status)
