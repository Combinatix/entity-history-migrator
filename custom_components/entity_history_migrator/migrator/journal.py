"""Persistent processing and audit journal."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
import logging
from pathlib import Path
from uuid import uuid4
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ..const import (
    JOURNAL_SCHEMA,
    JOURNAL_STORAGE_KEY,
    JOURNAL_STORAGE_VERSION,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
)
from .timeline import EntityTimeline, TimelineEvent
from ..enums import JournalStatus as Status, RepairDecision, WorkerInstruction
from .ownership import GapCheck

if TYPE_CHECKING:
    from .ledger import DeletionSegment
    from .manager import AnalysisResult

_LOGGER = logging.getLogger(__name__.replace('.migrator.', '.engine.'))

_JOURNAL_STATUSES = frozenset(Status)
_ACTIVE_STATUSES = frozenset({
    Status.PENDING, Status.ANALYZING, Status.READY, Status.MIGRATING,
    Status.APPROVED_CUSTOM_TARGET, Status.APPROVED_DELETE, Status.APPROVED_MERGE,
    Status.RETRY, Status.CONFLICT,
})
_MERGE_DISABLED = "Merge is disabled in this development build"


class VerifiedJournalStore(Store[dict[str, Any]]):
    """Use HA Store with atomic replacement and verify the actual saved envelope."""

    async def async_save(self, data: dict[str, Any]) -> None:
        await super().async_save(data)
        # HA Store can log a WriteError without raising, or defer a shutdown
        # save. Neither is sufficient evidence to admit a physical write.
        await self.hass.async_add_executor_job(self._verify_saved, data)

    def _verify_saved(self, data: dict[str, Any]) -> None:
        envelope = json.loads(Path(self.path).read_bytes())
        if envelope != {
            "version": self.version, "minor_version": self.minor_version,
            "key": self.key, "data": data,
        }:
            raise OSError("Journal save could not be verified on disk")


class JournalEntry(TypedDict):
    """Processing state for one immutable timeline revision."""

    timeline_event_id: str
    module: str
    status: str
    attempts: int
    last_error: str | None

    # Rename execution context is populated at claim time.
    registry_entry_id: NotRequired[str]
    rename_timestamp: NotRequired[str]
    old_entity_id: NotRequired[str]
    new_entity_id: NotRequired[str]
    next_retry_at: NotRequired[str | None]
    analyzed_at: NotRequired[str]
    duration_seconds: NotRequired[float]
    window_count: NotRequired[int]
    ready_windows: NotRequired[int]
    no_source_windows: NotRequired[int]
    conflict_windows: NotRequired[int]
    source_records: NotRequired[int]
    unknown_target_records: NotRequired[int]
    source_measurements: NotRequired[int]
    unknown_target_measurements: NotRequired[int]
    resolved_at: NotRequired[str]
    source_units: NotRequired[list[str]]
    target_units: NotRequired[list[str]]
    current_unit: NotRequired[str | None]
    current_unit_known: NotRequired[bool]
    merge_allowed: NotRequired[bool]
    merge_block_reason: NotRequired[str | None]
    custom_target_entity_id: NotRequired[str]
    write_attempts: NotRequired[int]
    write_expected_records: NotRequired[int]
    write_started_at: NotRequired[str]
    write_completed_at: NotRequired[str]
    write_operation: NotRequired[str]  # Persisted WorkerInstruction value.
    operation_id: NotRequired[str]
    write_expected_target_records: NotRequired[int]
    analysis_windows: NotRequired[list[dict[str, Any]]]
    unknown_intervals: NotRequired[list[dict[str, str]]]


class DeletionRequest(TypedDict):
    """A persisted decision for one deletion event and history store."""

    event_id: str
    registry_entry_id: str
    storage_identity: str
    decision: Literal["delete", "keep"]  # Persisted RepairDecision value.
    approved: list[DeletionSegment]
    status: Literal["queued", "review", "failed"]
    operation_id: NotRequired[str]
    module: NotRequired[str]


class ProcessingJournal:
    """Mutable processing state linked to immutable timeline event IDs."""

    _storage_failed = False

    @property
    def healthy(self) -> bool:
        return not self._storage_failed

    def __init__(self, hass: HomeAssistant) -> None:
        self._store = VerifiedJournalStore(
            hass,
            JOURNAL_STORAGE_VERSION,
            JOURNAL_STORAGE_KEY,
            atomic_writes=True,
            serialize_in_event_loop=False,
        )
        self._entries: list[JournalEntry] = []
        self._deletion_requests: list[DeletionRequest] = []
        self._gap_checks: dict[str, GapCheck] = {}
        self._lock = asyncio.Lock()
        # Session-only E2E timing overrides, keyed by allocated Registry Entry ID.
        self.diagnostic_delays: dict[str, int] | None = None

    async def async_load(self) -> None:
        """Load current-format processing state; reject old or invalid metadata."""
        data = await self._store.async_load()
        if data is None:
            return
        if not isinstance(data, dict) or data.get("schema") != JOURNAL_SCHEMA:
            raise ValueError("Invalid or legacy EHM Journal; clean-start metadata required")
        raw_entries = data.get("entries")
        requests = data.get("deletion_requests")
        checks = data.get("gap_checks")
        if (not isinstance(raw_entries, list) or not isinstance(requests, list)
                or not isinstance(checks, dict)
                or any(not isinstance(item, dict) or item.get("scope_id") != key
                       or item.get("status") != "unchecked" for key, item in checks.items())):
            raise ValueError("Invalid EHM Journal")
        if any(not isinstance(item, dict) or item.get("module") != "migrator"
               or not isinstance(item.get("timeline_event_id"), str) or not item["timeline_event_id"]
               or type(item.get("attempts")) is not int or item["attempts"] < 0
               or "last_error" not in item or not isinstance(item["last_error"], (str, type(None)))
               or item.get("status") not in _JOURNAL_STATUSES
               or (item.get("write_attempts") and not item.get("operation_id"))
               for item in raw_entries):
            raise ValueError("Invalid current-format migration operation identity")
        if any(not isinstance(item, dict) or item.get("module") != "migrator"
               or not item.get("operation_id") for item in requests):
            raise ValueError("Invalid current-format deletion operation identity")
        if any(item.get("decision") not in (RepairDecision.DELETE, RepairDecision.KEEP)
               for item in requests):
            raise ValueError("Invalid current-format deletion decision")
        self._counts = None
        self._entries = raw_entries
        self._deletion_requests = requests
        self._gap_checks = checks

    def has_processing_state(self) -> bool:
        """Include non-rename decisions when checking a clean start."""
        return bool(self._entries or self._deletion_requests or self._gap_checks)

    def gap_checks(self) -> tuple[GapCheck, ...]:
        """Return detached unchecked candidates; evaluation is a later build."""
        return tuple({**item, "scope": {**item["scope"], "units": list(item["scope"]["units"])}}
                     for item in self._gap_checks.values())

    async def async_reconcile(self, timeline: EntityTimeline) -> None:
        """Reconcile processing state with the immutable timeline after startup."""
        async with self._lock:
            events = [event for event in timeline.entries() if event["event_type"] != "baseline"]
            facts = {event["id"]: event for event in events}
            existing = {row["timeline_event_id"]: row for row in self._entries}
            if (len(existing) != len(self._entries) or len(facts) != len(events)
                    or not existing.keys() <= facts.keys()
                    or any(facts.get(req["event_id"], {}).get("event_type") != "delete"
                           or facts[req["event_id"]]["registry_entry_id"] != req["registry_entry_id"]
                           for req in self._deletion_requests)):
                raise ValueError("Journal does not match Timeline; restore matching metadata")

            # Timeline order also places a missing request before later registered work.
            entries = []
            for event in events:
                row = existing.get(event["id"])
                entry = dict(row) if row is not None else self._new_entry(event)
                entries.append(entry)
                if event["event_type"] != "rename":
                    if entry["status"] not in {Status.PENDING, Status.ANALYZING, Status.HANDLED, Status.FAILED} or entry.get("write_attempts"):
                        raise ValueError("Invalid lifecycle request state")
                    if entry["status"] == Status.ANALYZING:
                        entry["status"] = Status.PENDING
                    continue
                context = self._rename_context(event)
                if any(entry.get(key, value) != value for key, value in context.items()):
                    raise ValueError("Journal rename does not match Timeline")
                if entry["status"] == Status.HANDLED:
                    raise ValueError("Rename cannot use the lifecycle-only handled status")
                if entry["status"] not in {Status.PENDING, Status.SUPERSEDED} and not context.keys() <= entry.keys():
                    raise ValueError("Missing rename context")
                if timeline.current_rename_revision(event["registry_entry_id"]) != event["id"]:
                    if entry["status"] in _ACTIVE_STATUSES:
                        entry["status"] = Status.SUPERSEDED
                        entry["next_retry_at"] = None
                    continue

                if entry["status"] == Status.ANALYZING:
                    entry["status"] = Status.PENDING
                    entry["last_error"] = (
                        "Recovered after Home Assistant restart while analyzing"
                    )
                    entry["next_retry_at"] = None

                if entry["status"] == Status.MIGRATING:
                    # Do not guess which write step completed before a crash.
                    # Restore the approved operation and let the writer infer
                    # progress from verified source/target counts in the DB.
                    operation = entry.get("write_operation")
                    entry["status"] = {
                        WorkerInstruction.MIGRATE: Status.READY,
                        WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE: Status.APPROVED_DELETE,
                        WorkerInstruction.ARCHIVE_AND_MIGRATE: Status.APPROVED_CUSTOM_TARGET,
                    }.get(operation, Status.FAILED)
                    entry["last_error"] = (
                        "Recovered after Home Assistant restart while migrating"
                    )
                    entry["next_retry_at"] = None

            if entries != self._entries:
                await self._async_save_locked(entries=entries)

    async def async_register_event(self, event: TimelineEvent) -> JournalEntry:
        """Append exactly once, without interpreting prior events or modifying them."""
        async with self._lock:
            for entry in self._entries:
                if entry["timeline_event_id"] == event["id"]:
                    return deepcopy(entry)
            entry = self._new_entry(event)
            await self._async_save_locked(entries=[*self._entries, entry])
            return deepcopy(entry)

    async def async_claim_next(
        self,
        settling_delay_seconds: int,
        timeline: EntityTimeline,
    ) -> JournalEntry | None:
        """Claim the first eligible event and retire stale Rename work under one lock."""
        now = datetime.now(UTC)

        async with self._lock:
            entries = list(self._entries)
            selected = None
            changed = False
            for index, row in enumerate(entries):
                if row["status"] not in _ACTIVE_STATUSES:
                    continue
                event = timeline.event_by_id(row["timeline_event_id"])
                owner = event["registry_entry_id"]
                if event["event_type"] == "rename":
                    if timeline.current_rename_revision(owner) != event["id"]:
                        entries[index] = {**row, "status": Status.SUPERSEDED, "next_retry_at": None}
                        changed = True
                        continue
                    delay = (self.diagnostic_delays or {}).get(owner, settling_delay_seconds)
                    if datetime.fromisoformat(event["event_timestamp"]) > now - timedelta(seconds=delay):
                        continue
                if selected is not None or row["status"] not in {Status.PENDING, Status.RETRY}:
                    continue
                retry_at = row.get("next_retry_at")
                if retry_at and datetime.fromisoformat(retry_at) > now:
                    continue
                selected = (index, event)

            if selected is None:
                if changed:
                    await self._async_save_locked(entries=entries)
                return None

            index, event = selected
            entry = entries[index] = dict(entries[index])
            if event["event_type"] == "rename":
                entry.update(self._rename_context(event))
            entry["status"] = Status.ANALYZING
            entry["attempts"] += 1
            entry["last_error"] = None
            entry["next_retry_at"] = None
            await self._async_save_locked(entries=entries)
            return {**deepcopy(entry), "registry_entry_id": event["registry_entry_id"]}

    def _write_candidates(
        self, timeline: EntityTimeline, status: str, operation: WorkerInstruction,
    ) -> list[JournalEntry]:
        """Select eligible current writes without mutating the Journal."""
        conflict = operation in (
            WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE,
            WorkerInstruction.ARCHIVE_AND_MIGRATE,
        )
        return [
            entry for entry in self._entries
            if entry["status"] == status
            and int(entry.get("unknown_target_records" if conflict else "source_records", 0)) > 0
            and (operation != WorkerInstruction.ARCHIVE_AND_MIGRATE or bool(entry.get("custom_target_entity_id")))
            and timeline.current_rename_revision(entry["registry_entry_id"]) == entry["timeline_event_id"]
        ]

    def has_write_work(self, timeline: EntityTimeline, write_enabled: bool, storage_identity: str) -> bool:
        """Preserve write-before-analysis admission without claiming a Worker job."""
        if write_enabled and (
            any(entry["status"] == Status.MIGRATING for entry in self.current_entries(timeline))
            or any(self._write_candidates(timeline, status, operation) for status, operation in (
                (Status.APPROVED_CUSTOM_TARGET, WorkerInstruction.ARCHIVE_AND_MIGRATE),
                (Status.APPROVED_DELETE, WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE),
                (Status.READY, WorkerInstruction.MIGRATE),
            ))
        ):
            return True
        return self.next_deletion_request(storage_identity) is not None

    async def _async_claim_write(
        self, timeline: EntityTimeline, status: str, operation: WorkerInstruction,
    ) -> JournalEntry | None:
        """Claim a current reviewed write using the shared admission rules."""
        if operation == WorkerInstruction.MERGE:
            return None
        operation = WorkerInstruction(operation)
        expected_status = {
            WorkerInstruction.MIGRATE: Status.READY,
            WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE: Status.APPROVED_DELETE,
            WorkerInstruction.ARCHIVE_AND_MIGRATE: Status.APPROVED_CUSTOM_TARGET,
        }.get(operation)
        if expected_status is None or expected_status != status:
            raise ValueError("Unsupported or mismatched migration instruction")
        async with self._lock:
            conflict = operation in (
                WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE,
                WorkerInstruction.ARCHIVE_AND_MIGRATE,
            )
            candidates = self._write_candidates(timeline, status, operation)
            if not candidates:
                return None
            selected = min(candidates, key=lambda item: item["rename_timestamp"])
            entries = [dict(item) for item in self._entries]
            entry = self._find(selected["timeline_event_id"], entries)
            entry["status"] = Status.MIGRATING
            entry["write_operation"] = operation.value
            entry.setdefault("operation_id", str(uuid4()))
            entry["module"] = "migrator"
            entry["write_attempts"] = int(entry.get("write_attempts", 0)) + 1
            entry.setdefault("write_expected_records", int(entry.get("source_records", 0)))
            if conflict:
                entry.setdefault("write_expected_target_records", int(entry.get("unknown_target_records", 0)))
            entry.setdefault("write_started_at", datetime.now(UTC).isoformat())
            if conflict:
                entry["analysis_windows"] = deepcopy(entry.get("analysis_windows", []))
                for window in entry["analysis_windows"]:
                    if window["unknown_target_records"]:
                        window.setdefault("target_segment_id", str(uuid4()))
            entry["last_error"] = None
            entry["next_retry_at"] = None
            await self._async_save_locked(entries=entries)
            return deepcopy(entry)

    async def async_claim_ready_for_write(self, timeline: EntityTimeline) -> JournalEntry | None:
        return await self._async_claim_write(timeline, Status.READY, WorkerInstruction.MIGRATE)

    async def async_claim_merge_for_write(self, timeline: EntityTimeline) -> JournalEntry | None:
        return None  # Merge is disabled in this development build.

    async def async_claim_delete_for_write(self, timeline: EntityTimeline) -> JournalEntry | None:
        return await self._async_claim_write(timeline, Status.APPROVED_DELETE, WorkerInstruction.DELETE_CONFLICT_AND_MIGRATE)

    async def async_claim_custom_target_for_write(self, timeline: EntityTimeline) -> JournalEntry | None:
        return await self._async_claim_write(timeline, Status.APPROVED_CUSTOM_TARGET, WorkerInstruction.ARCHIVE_AND_MIGRATE)

    async def async_mark_write_completed(
        self,
        timeline_event_id: str,
        timeline: EntityTimeline,
    ) -> bool:
        """Persist successful completion only if the revision is still current."""
        async with self._lock:
            entries = [dict(item) for item in self._entries]
            entry = self._find(timeline_event_id, entries)
            if (
                timeline.current_rename_revision(entry["registry_entry_id"])
                != timeline_event_id
            ):
                entry["status"] = Status.SUPERSEDED
                entry["last_error"] = (
                    "Write completed after a newer rename revision appeared"
                )
                await self._async_save_locked(entries=entries)
                return False

            entry["status"] = Status.COMPLETED
            entry["last_error"] = None
            entry["next_retry_at"] = None
            entry["write_completed_at"] = datetime.now(UTC).isoformat()
            await self._async_save_locked(entries=entries)
            return True

    async def async_mark_write_failed(
        self,
        timeline_event_id: str,
        error: str,
    ) -> None:
        """Persist a write failure without automatic retry."""
        await self.async_mark_failed(timeline_event_id, f"Write failed: {error}")

    async def async_finish(
        self,
        timeline_event_id: str,
        *,
        status: str,
        analyzed_at: str,
        result: AnalysisResult,
    ) -> bool:
        """Persist analysis unless the revision became obsolete meanwhile."""
        async with self._lock:
            entries = [dict(item) for item in self._entries]
            entry = self._find(timeline_event_id, entries)

            if entry["status"] == Status.SUPERSEDED:
                return False

            entry["status"] = status
            entry["last_error"] = None
            entry["next_retry_at"] = None
            entry["analyzed_at"] = analyzed_at
            entry["duration_seconds"] = round(result["duration_seconds"], 3)
            entry["window_count"] = len(result["windows"])
            for key in ("ready_windows", "no_source_windows", "conflict_windows",
                        "source_records", "unknown_target_records", "source_measurements",
                        "unknown_target_measurements", "current_unit", "current_unit_known"):
                entry[key] = result[key]
            entry["source_units"] = sorted(set(result["source_units"]))
            entry["target_units"] = sorted(set(result["target_units"]))
            entry["merge_allowed"] = False
            entry["merge_block_reason"] = _MERGE_DISABLED
            entry["unknown_intervals"] = deepcopy(result["unknown_intervals"])
            checks = dict(self._gap_checks)
            for check in result["gap_checks"]:
                if check["registry_entry_id"] != entry["registry_entry_id"] or check["status"] != "unchecked":
                    raise ValueError("Invalid unevaluated monitoring gap scope")
                checks.setdefault(check["scope_id"], deepcopy(check))
            entry["analysis_windows"] = [
                {
                    "entity_id": str(window["entity_id"]),
                    "logical_entity_id": str(
                        window.get("logical_entity_id", window["entity_id"])
                    ),
                    "start": str(window["start"]),
                    "stop": str(window["stop"]),
                    "segment_id": window.get("segment_id"),
                    "segment_revision": window.get("segment_revision", 0),
                    "source_records": int(window["source_records"]),
                    "unknown_target_records": int(window["unknown_target_records"]),
                    "source_units": sorted(set(window.get("source_units", []))),
                    "target_units": sorted(set(window.get("target_units", []))),
                    "source_measurements": int(window.get("source_measurements", 0)),
                    "unknown_target_measurements": int(
                        window.get("unknown_target_measurements", 0)
                    ),
                }
                for window in result["windows"]
            ]
            entry.pop("custom_target_entity_id", None)
            await self._async_save_locked(entries=entries, gap_checks=checks)
            return True

    async def async_mark_superseded(self, timeline_event_id: str) -> None:
        """Mark an obsolete revision as superseded."""
        async with self._lock:
            entries = [dict(item) for item in self._entries]
            entry = self._find(timeline_event_id, entries)
            entry["status"] = Status.SUPERSEDED
            entry["next_retry_at"] = None
            await self._async_save_locked(entries=entries)

    async def async_mark_handled(self, event_ids: set[str], *, startup: bool = False) -> None:
        """Finish lifecycle handling only. Keep/Delete approvals have their own state."""
        eligible = {Status.PENDING, Status.ANALYZING}
        if startup:
            eligible.add(Status.FAILED)
        async with self._lock:
            entries = [
                {**row, "status": Status.HANDLED, "last_error": None}
                if row["timeline_event_id"] in event_ids and row["status"] in eligible
                else row for row in self._entries
            ]
            if entries != self._entries:
                await self._async_save_locked(entries=entries)

    def has_pending_lifecycle(self, timeline: EntityTimeline) -> bool:
        """Keep scans and diagnostic fixtures behind deferred lifecycle handling."""
        return any(row["status"] in {Status.PENDING, Status.ANALYZING}
                   and timeline.event_by_id(row["timeline_event_id"])["event_type"] != "rename"
                   for row in self._entries)

    async def async_mark_retry(
        self,
        timeline_event_id: str,
        error: str,
    ) -> tuple[int, str]:
        """Schedule a transient failure using bounded exponential backoff."""
        async with self._lock:
            entries = [dict(item) for item in self._entries]
            entry = self._find(timeline_event_id, entries)

            if entry["status"] == Status.SUPERSEDED:
                return 0, datetime.now(UTC).isoformat()

            # attempts increments when claimed: 1=>30s, 2=>60s, 3=>120s...
            exponent = max(0, entry["attempts"] - 1)
            delay = min(RETRY_BASE_SECONDS * (2**exponent), RETRY_MAX_SECONDS)
            retry_at = datetime.now(UTC) + timedelta(seconds=delay)

            entry["status"] = Status.RETRY
            entry["last_error"] = error
            entry["next_retry_at"] = retry_at.isoformat()
            await self._async_save_locked(entries=entries)
            return delay, retry_at.isoformat()

    async def async_mark_failed(self, timeline_event_id: str, error: str) -> None:
        """Persist a permanent processing failure."""
        async with self._lock:
            entries = [dict(item) for item in self._entries]
            entry = self._find(timeline_event_id, entries)
            if entry["status"] == Status.SUPERSEDED:
                return
            entry["status"] = Status.FAILED
            entry["last_error"] = error
            entry["next_retry_at"] = None
            await self._async_save_locked(entries=entries)


    async def async_set_resolutions(
        self,
        timeline_event_ids: list[str],
        resolution: str,
        timeline: EntityTimeline,
        *,
        custom_target_entity_id: str | None = None,
    ) -> int:
        """Resolve current conflict revisions in one atomic journal save."""
        if resolution not in {
            Status.APPROVED_CUSTOM_TARGET,
            Status.APPROVED_DELETE,
            Status.IGNORED,
        }:
            raise ValueError(f"Unsupported conflict resolution: {resolution}")

        if (
            resolution == Status.APPROVED_CUSTOM_TARGET
            and not custom_target_entity_id
        ):
            raise ValueError("Custom target resolution requires an entity_id")

        changed = 0

        async with self._lock:
            entries = [dict(item) for item in self._entries]
            for timeline_event_id in timeline_event_ids:
                entry = self._find(timeline_event_id, entries)

                # A Repairs flow can remain open while another rename happens.
                # Never approve a stale historical revision.
                if (
                    entry["status"] != Status.CONFLICT
                    or timeline.current_rename_revision(entry["registry_entry_id"])
                    != timeline_event_id
                ):
                    continue

                entry["status"] = resolution
                entry["last_error"] = None
                entry["next_retry_at"] = None
                entry["resolved_at"] = datetime.now(UTC).isoformat()
                if resolution == Status.APPROVED_CUSTOM_TARGET:
                    entry["custom_target_entity_id"] = custom_target_entity_id  # type: ignore[assignment]
                else:
                    entry.pop("custom_target_entity_id", None)
                changed += 1

            if changed:
                await self._async_save_locked(entries=entries)

        return changed

    def entries(self) -> tuple[JournalEntry, ...]:
        """Return detached audit history."""
        return tuple(deepcopy(entry) for entry in self._entries)

    @staticmethod
    def _is_current(entry: JournalEntry, timeline: EntityTimeline) -> bool:
        event_id = entry["timeline_event_id"]
        owner = entry.get("registry_entry_id") or timeline.event_by_id(event_id)["registry_entry_id"]
        return timeline.current_rename_revision(owner) == event_id

    def current_entries(self, timeline: EntityTimeline) -> tuple[JournalEntry, ...]:
        """Expose detached current Rename revisions."""
        return tuple(deepcopy(row) for row in self._entries if self._is_current(row, timeline))

    _counts: tuple[object, Counter, Counter] | None = None

    def status_counts(self, timeline: EntityTimeline) -> tuple[Counter, Counter]:
        """Share counts across sensors until either published snapshot changes."""
        if self._counts is None or self._counts[0] is not timeline.revision:
            current, history = Counter(), Counter()
            for row in self._entries:
                history[row["status"]] += 1
                if self._is_current(row, timeline):
                    current[row["status"]] += 1
            self._counts = timeline.revision, current, history
        _, current, history = self._counts
        return current.copy(), history.copy()

    def summary(self, timeline: EntityTimeline) -> dict[str, int]:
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

        for entry in self.current_entries(timeline):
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

    def current_conflicts(
        self,
        timeline: EntityTimeline,
    ) -> tuple[JournalEntry, ...]:
        """Return unresolved current conflict revisions."""
        return tuple(
            entry
            for entry in self.current_entries(timeline)
            if entry["status"] == Status.CONFLICT
        )

    def deletion_request(
        self, storage_identity: str, event_id: str,
    ) -> DeletionRequest | None:
        return next(
            (request for request in self._deletion_requests
             if request["storage_identity"] == storage_identity
             and request["event_id"] == event_id),
            None,
        )

    def next_deletion_request(self, storage_identity: str) -> DeletionRequest | None:
        return next(
            (request for request in self._deletion_requests
             if request["storage_identity"] == storage_identity
             and request["status"] == "queued"),
            None,
        )

    async def async_deletion_request_snapshot(
        self, storage_identity: str, event_id: str,
    ) -> DeletionRequest | None:
        """Wait for any in-flight durable approval before deciding restoration."""
        async with self._lock:
            return self.deletion_request(storage_identity, event_id)

    async def async_enqueue_deletion_request(
        self, request: DeletionRequest, *, allow_new: Callable[[], bool] | None = None,
    ) -> bool:
        """Accept an approval atomically, rejecting stale unapproved restorations."""
        async with self._lock:
            decision = RepairDecision(request["decision"])
            if decision not in (RepairDecision.DELETE, RepairDecision.KEEP):
                raise ValueError("Unsupported deletion decision")
            previous = self.deletion_request(request["storage_identity"], request["event_id"])
            if previous is not None and previous["status"] == "queued":
                return False
            # A previously approved review/failed request remains actionable.
            # New approvals must still be valid at the point of admission.
            if previous is None and allow_new is not None and not allow_new():
                return False
            if previous and previous.get("operation_id"):
                if previous["decision"] != request["decision"]:
                    return False
                # A resubmission must never expand an already admitted plan.
                # Preserve the original approval for partial-operation recovery.
                request = {**request, "approved": previous["approved"]}
            request = {**deepcopy(request), "decision": decision.value, "module": "migrator",
                       "operation_id": previous["operation_id"] if previous and previous.get("operation_id") else str(uuid4())}
            await self._async_replace_deletion_request(previous, request)
            return True

    async def async_finish_deletion_request(
        self,
        request: DeletionRequest,
        status: Literal["review", "failed"] | None = None,
    ) -> None:
        async with self._lock:
            replacement = None if status is None else {**request, "status": status}
            await self._async_replace_deletion_request(request, replacement)

    async def _async_replace_deletion_request(
        self,
        previous: DeletionRequest | None,
        replacement: DeletionRequest | None,
    ) -> None:
        requests = [
            request for request in self._deletion_requests if request is not previous
        ]
        if replacement is not None:
            requests.append(replacement)
        await self._async_save_locked(deletion_requests=requests)
        self._deletion_requests = requests

    @staticmethod
    def _new_entry(event: TimelineEvent) -> JournalEntry:
        if event["event_type"] not in {"create", "rename", "delete", "restore"}:
            raise ValueError("Unsupported lifecycle event")
        return {
            "timeline_event_id": event["id"],
            "module": "migrator",
            "status": Status.PENDING,
            "attempts": 0,
            "last_error": None,
        }

    @staticmethod
    def _rename_context(event: TimelineEvent) -> dict[str, str]:
        """Retain the existing execution plan interface for Rename consumers."""
        return {
            "registry_entry_id": event["registry_entry_id"],
            "rename_timestamp": event["event_timestamp"],
            "old_entity_id": event["previous_entity_id"],
            "new_entity_id": event["entity_id"],
        }

    @staticmethod
    def _find(timeline_event_id: str, entries: list[JournalEntry]) -> JournalEntry:
        for entry in entries:
            if entry["timeline_event_id"] == timeline_event_id:
                return entry
        raise KeyError(timeline_event_id)

    async def _async_save_locked(
        self, *, entries: list[JournalEntry] | None = None,
        gap_checks: dict[str, GapCheck] | None = None,
        deletion_requests: list[DeletionRequest] | None = None,
    ) -> None:
        """Publish a staged snapshot only after its save is verified.

        A cancellation may arrive while HA is writing the file. Drain the save
        under the Journal lock; publish a successful save before propagating
        cancellation. A failed or ambiguous save requires reload.
        """
        if self._storage_failed:
            raise RuntimeError("Journal storage failed; reload EHM before further work")
        state = {
            "schema": JOURNAL_SCHEMA,
            "entries": self._entries if entries is None else entries,
            "gap_checks": self._gap_checks if gap_checks is None else gap_checks,
            "deletion_requests": self._deletion_requests if deletion_requests is None else deletion_requests,
        }
        work = asyncio.ensure_future(self._store.async_save(state))
        cancelled = False
        try:
            while not work.done():
                try:
                    await asyncio.shield(work)
                except asyncio.CancelledError:
                    cancelled = True
            work.result()
        except BaseException:
            self._storage_failed = True
            raise
        self._counts = None
        self._entries = state["entries"]
        self._gap_checks = state["gap_checks"]
        self._deletion_requests = state["deletion_requests"]
        if cancelled:
            raise asyncio.CancelledError
