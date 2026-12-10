"""Persistent database-side migration ledger helpers."""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
from uuid import NAMESPACE_URL, uuid5
from typing import TYPE_CHECKING, Iterable, TypedDict

from ..backends.base import HistoryBackend, LedgerEntry
from .ownership import OwnershipTimelineError, closed_ownership_intervals
from .segment_model import (
    HistorySegment, classify_ownership, latest_segment_snapshots,
    segment_record_id, snapshot_from_entry, validate_snapshot,
    _history_timestamp_ns,
)

if TYPE_CHECKING:
    from .journal import JournalEntry
    from .timeline import TimelineEvent

def evidence_id(*parts: str) -> str:
    """Stable UUID for observations and other system evidence."""
    return str(uuid5(NAMESPACE_URL, "ehm:evidence:" + "|".join(parts)))


def observed_segment_id(owner: str, alias: str, start: str, stop: str) -> str:
    return evidence_id("segment", owner, alias, start, stop)


class DeletionSegment(TypedDict):
    """Physical interval and counts shown when Delete is approved."""

    logical_entity_id: str
    physical_entity_id: str
    start: str
    stop: str
    record_count: int
    measurement_count: int
    segment_id: str
    segment_revision: int


class LedgerRecoveryRequired(ValueError):
    """Existing evidence blocks new analysis until recovery is resolved."""


class DeletionPlanChanged(RuntimeError):
    """The approved deletion no longer matches current history."""


def _segment_key(segment: DeletionSegment | LedgerEntry) -> str:
    return segment["segment_id"]


def make_ledger_entry(
    *, registry_entry_id: str, timeline_event_id: str, operation_id: str,
    logical_entity_id: str, physical_entity_id: str, start: str, stop: str,
    record_count: int, marker: str = "", segment_id: str = "",
    segment_revision: int = 0, segment_state: str = "",
    created_at: str | None = None,
) -> LedgerEntry:
    """Create either an independent operation marker or a full segment snapshot."""
    if marker:
        if segment_id or segment_revision or segment_state or start != stop:
            raise ValueError("Invalid Ledger marker")
        raw = f"{registry_entry_id}|{timeline_event_id}|{operation_id}|{marker}"
        record_id = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    else:
        record_id = segment_record_id(segment_id, segment_revision)
    row: LedgerEntry = {
        "record_id": record_id,
        "registry_entry_id": registry_entry_id,
        "timeline_event_id": timeline_event_id,
        "operation_id": operation_id,
        "record_type": "marker" if marker else "segment",
        "marker": marker,
        "segment_id": segment_id,
        "segment_revision": segment_revision,
        "segment_state": segment_state,
        "logical_entity_id": logical_entity_id,
        "physical_entity_id": physical_entity_id,
        "start": start, "stop": stop,
        "record_count": int(record_count),
        "created_at": created_at or datetime.now(UTC).isoformat(),
    }
    if not marker:
        validate_snapshot(snapshot_from_entry(row))
    return row


def latest_segment_states(entries: Iterable[LedgerEntry]) -> dict[str, HistorySegment]:
    """Resolve complete revisions into the shared in-memory segment model."""
    return latest_segment_snapshots(
        snapshot_from_entry(row) for row in entries if row["record_type"] == "segment"
    )


def owner_interval_states(entries: Iterable[LedgerEntry], owner: str) -> dict[tuple[str, str, str], HistorySegment]:
    """Index the current whole segments for the existing timeline algorithm."""
    result = {}
    for row in latest_segment_states(entries).values():
        if row["registry_entry_id"] != owner:
            continue
        key = (row["logical_entity_id"], row["start"], row["stop"])
        if key in result:
            raise ValueError("Duplicate Ledger segment for one logical interval")
        result[key] = row
    return result


def alias_segment_history(backend: HistoryBackend, entity_id: str, *,
                          include_logical: bool = False, read=None):
    """Resolve complete revisions using the same Ledger lookup for OA and write guards.

    Logical aliases supply historical exclusion evidence for OA. A write guard
    needs only physical alias history. The optional read wrapper records OA I/O.
    """
    if read is None:
        def read(method, *args):
            return method(*args)
    matching = read(backend.list_ledger_entries_by_physical, entity_id)
    if include_logical:
        matching = [*matching, *read(backend.list_ledger_entries_by_logical, entity_id)]
    ids = {row["segment_id"] for row in matching if row["record_type"] == "segment"}
    rows = read(backend.list_ledger_entries_by_segments, ids) if ids else []
    states = latest_segment_states(rows)
    if set(states) != ids:
        raise ValueError("Missing complete Ledger segment history")
    return rows, states


def physical_segment_states(backend: HistoryBackend, entity_id: str) -> list[HistorySegment]:
    """Find current claims using all revisions of every historically matching UUID."""
    _, states = alias_segment_history(backend, entity_id)
    return [states[sid] for sid in sorted(states)
            if states[sid]["physical_entity_id"] == entity_id
            and states[sid]["segment_state"] != "deleted"]


def assert_exclusive_scope(backend: HistoryBackend, entity_id: str, start: str,
                           stop: str, allowed_ids: set[str]) -> None:
    """Never allow a write to intersect another live Ledger segment."""
    for row in physical_segment_states(backend, entity_id):
        if (row["segment_id"] not in allowed_ids
                and _history_timestamp_ns(row["start"]) < _history_timestamp_ns(stop)
                and _history_timestamp_ns(start) < _history_timestamp_ns(row["stop"])):
            raise ValueError("Write intersects a protected Ledger segment")


def append_segment_state(
    backend: HistoryBackend, *, registry_entry_id: str, timeline_event_id: str,
    operation_id: str, logical_entity_id: str, physical_entity_id: str,
    start: str, stop: str, record_count: int, segment_id: str,
    segment_revision: int, segment_state: str = "normal",
    created_at: str | None = None,
) -> None:
    backend.append_ledger_entry(make_ledger_entry(
        registry_entry_id=registry_entry_id, timeline_event_id=timeline_event_id,
        operation_id=operation_id, logical_entity_id=logical_entity_id,
        physical_entity_id=physical_entity_id, start=start, stop=stop,
        record_count=record_count, segment_id=segment_id,
        segment_revision=segment_revision, segment_state=segment_state,
        created_at=created_at,
    ))


def append_operation_marker(
    backend: HistoryBackend, *, registry_entry_id: str, timeline_event_id: str,
    operation_id: str, entity_id: str, timestamp: str, marker: str,
    record_count: int = 0,
) -> None:
    backend.append_ledger_entry(make_ledger_entry(
        registry_entry_id=registry_entry_id, timeline_event_id=timeline_event_id,
        operation_id=operation_id, marker=marker, logical_entity_id=entity_id,
        physical_entity_id=entity_id, start=timestamp, stop=timestamp,
        record_count=record_count,
    ))


def ensure_deletion_ledger_entry(
    backend: HistoryBackend,
    event: TimelineEvent,
) -> LedgerEntry | None:
    """Persist the final trusted interval of one deleted registry entity.

    Deletion never changes history. The ledger row only records that this exact
    alias/time interval belonged to the stable registry identity, which allows
    later orphan analysis to distinguish owned history from same-name leftovers.
    """
    if event.get("event_type") != "delete":
        return None

    registry_entry_id = str(event["registry_entry_id"])
    event_id = str(event["id"])
    existing = backend.list_ledger_entries(registry_entry_id)
    for item in existing:
        if item["marker"] == "deleted" and item["timeline_event_id"] == event_id:
            return item

    entity_id = str(event["entity_id"])
    stop = str(event["event_timestamp"])
    # All current-format deletions use a zero-length audit marker.
    entry = make_ledger_entry(
        registry_entry_id=registry_entry_id,
        timeline_event_id=event_id,
        operation_id=evidence_id("deletion", event_id),
        marker="deleted",
        logical_entity_id=entity_id,
        physical_entity_id=entity_id,
        start=stop,
        stop=stop,
        record_count=0,
        created_at=stop,
    )
    backend.append_ledger_entry(entry)
    return entry



_DELETION_DECISION_KINDS = {
    "deleted_keep_complete": "keep_complete",
    "deleted_delete_complete": "delete_complete",
}
_DELETION_PENDING_KINDS = {
    "deleted_keep_pending": "keep_pending",
    "deleted_delete_pending": "delete_pending",
}


def completed_deletion_ids(entries: Iterable[LedgerEntry]) -> set[str]:
    """Return deletion events with both ownership metadata and completion proof.

    Used only as a positive startup shortcut. Never infer completion from an
    absent decision or from a pending marker. No persistent cache is created.
    """
    recorded = {item["timeline_event_id"] for item in entries if item["marker"] == "deleted"}
    completed = {item["timeline_event_id"] for item in entries
                 if item["marker"] in _DELETION_DECISION_KINDS}
    return recorded & completed


def deletion_decision_state(
    backend: HistoryBackend,
    event: TimelineEvent,
) -> str | None:
    """Return completed or interrupted user-decision state for this deletion."""
    event_id = str(event["id"])
    entries = backend.list_ledger_entries(str(event["registry_entry_id"]))
    for item in entries:
        if item["timeline_event_id"] == event_id and item["marker"] in _DELETION_DECISION_KINDS:
            return _DELETION_DECISION_KINDS[item["marker"]]
    for item in entries:
        if item["timeline_event_id"] == event_id and item["marker"] in _DELETION_PENDING_KINDS:
            return _DELETION_PENDING_KINDS[item["marker"]]
    return None


def has_deletion_decision(backend: HistoryBackend, event: TimelineEvent) -> bool:
    """Return whether a complete user decision was persisted for this deletion."""
    return deletion_decision_state(backend, event) in {"keep_complete", "delete_complete"}


def _pending_deletion_record_count(
    backend: HistoryBackend,
    event: TimelineEvent,
    fallback: int,
) -> int:
    """Keep the originally approved count when resuming a partial operation."""
    event_id = str(event["id"])
    for item in backend.list_ledger_entries(str(event["registry_entry_id"])):
        if (
            item["timeline_event_id"] == event_id
            and item["marker"] in _DELETION_PENDING_KINDS
        ):
            return int(item["record_count"])
    return fallback


def _append_deletion_intent(
    backend: HistoryBackend,
    event: TimelineEvent,
    *,
    decision: str,
    record_count: int,
    operation_id: str,
) -> None:
    """Persist the selected action before any per-segment work begins."""
    kind = "deleted_keep_pending" if decision == "keep" else "deleted_delete_pending"
    append_operation_marker(
        backend, registry_entry_id=str(event["registry_entry_id"]),
        timeline_event_id=str(event["id"]), operation_id=operation_id,
        entity_id=str(event["entity_id"]), timestamp=str(event["event_timestamp"]),
        marker=kind, record_count=record_count,
    )


def deletion_history_segments(
    backend: HistoryBackend,
    event: TimelineEvent,
) -> list[DeletionSegment]:
    """Return the current physical locations of proven history for a deletion."""
    entries = backend.list_ledger_entries(str(event["registry_entry_id"]))
    states = latest_segment_states(entries)
    result: list[DeletionSegment] = []
    deletion_stop = str(event["event_timestamp"])
    for state in sorted(states.values(), key=lambda item: (item["start"], item["stop"])):
        physical_entity_id = str(state["physical_entity_id"])
        start = str(state["start"])
        stop = str(state["stop"])
        # A later restore can create new owned intervals for the same registry
        # identity. A Repair for this deletion must never touch post-deletion data.
        if (state["registry_entry_id"] != str(event["registry_entry_id"])
                or state["segment_state"] != "normal" or stop > deletion_stop):
            continue
        records = (
            0
            if start == stop
            else backend.count_records(physical_entity_id, start=start, stop=stop)
        )
        measurements = (
            0
            if records == 0
            else backend.count_measurements(
                physical_entity_id, start=start, stop=stop
            )
        )
        result.append(
            {
                "logical_entity_id": str(state["logical_entity_id"]),
                "physical_entity_id": physical_entity_id,
                "start": start,
                "stop": stop,
                "record_count": records,
                "measurement_count": measurements,
                "segment_id": state["segment_id"],
                "segment_revision": state["segment_revision"],
            }
        )
    return result


def summarize_deletion_segments(
    segments: list[DeletionSegment],
) -> dict[str, str | int]:
    """Summarize the same snapshot used to approve a deletion."""
    return {
        "segments": len(segments),
        "record_count": sum(item["record_count"] for item in segments),
        "measurement_count": sum(item["measurement_count"] for item in segments),
        "start": min((item["start"] for item in segments), default=""),
        "stop": max((item["stop"] for item in segments), default=""),
    }


def _append_deletion_completion(
    backend: HistoryBackend,
    event: TimelineEvent,
    *,
    decision_kind: str,
    total_records: int,
    operation_id: str,
) -> None:
    """Record completion after all intervals have been processed."""
    append_operation_marker(
        backend, registry_entry_id=str(event["registry_entry_id"]),
        timeline_event_id=str(event["id"]), operation_id=operation_id,
        entity_id=str(event["entity_id"]), timestamp=str(event["event_timestamp"]),
        marker=decision_kind, record_count=total_records,
    )


def _verify_decision_operation(backend: HistoryBackend, event: TimelineEvent,
                               operation_id: str) -> None:
    """A missing Journal cannot authorize a different operation over an old decision."""
    for row in backend.list_ledger_entries(str(event["registry_entry_id"])):
        if (row["timeline_event_id"] == event["id"]
                and row["marker"] in {*_DELETION_DECISION_KINDS, *_DELETION_PENDING_KINDS}
                and row["operation_id"] != operation_id):
            raise DeletionPlanChanged("Deletion decision belongs to another operation")


def keep_deletion_history(
    backend: HistoryBackend,
    event: TimelineEvent,
    operation_id: str,
) -> None:
    """Record that the user intentionally retained all proven history."""
    state = deletion_decision_state(backend, event)
    _verify_decision_operation(backend, event, operation_id)
    if state == "keep_complete":
        return
    if state in {"delete_complete", "delete_pending"}:
        raise RuntimeError("A Delete decision already exists")

    ensure_deletion_ledger_entry(backend, event)
    segments = deletion_history_segments(backend, event)
    count = sum(segment["record_count"] for segment in segments)
    total_records = (
        _pending_deletion_record_count(backend, event, count)
        if state == "keep_pending"
        else count
    )
    if state is None:
        _append_deletion_intent(
            backend, event, decision="keep", record_count=total_records, operation_id=operation_id
        )
    # Keep does not change ownership, location or segment state.
    _append_deletion_completion(
        backend, event, decision_kind="deleted_keep_complete",
        total_records=total_records, operation_id=operation_id,
    )


def delete_deletion_history(
    backend: HistoryBackend,
    event: TimelineEvent,
    approved: list[DeletionSegment],
    operation_id: str,
) -> None:
    """Delete and verify each approved physical interval, resuming safely."""
    if not backend.write_enabled or not backend.capabilities.supports_delete:
        raise PermissionError("The configured backend does not allow deletion")
    state = deletion_decision_state(backend, event)
    _verify_decision_operation(backend, event, operation_id)
    if state == "delete_complete":
        return
    if state in {"keep_complete", "keep_pending"}:
        raise RuntimeError("A Keep decision already exists")

    approved_by_id = {_segment_key(segment): segment for segment in approved}
    if len(approved_by_id) != len(approved):
        raise DeletionPlanChanged("Duplicate approved deletion segment")
    completed = set()
    for entry in backend.list_ledger_entries_by_operation(operation_id):
        if entry["record_type"] != "segment":
            continue
        original = approved_by_id.get(entry["segment_id"])
        if (original is None or entry["segment_state"] != "deleted"
                or entry["timeline_event_id"] != event["id"]
                or entry["registry_entry_id"] != str(event["registry_entry_id"])
                or entry["segment_revision"] != original["segment_revision"] + 1
                or any(entry[key] != original[key] for key in
                       ("logical_entity_id", "physical_entity_id", "start", "stop"))
                or entry["record_count"] != 0):
            raise DeletionPlanChanged("Unexpected deletion recovery evidence")
        if backend.count_records(entry["physical_entity_id"], start=entry["start"], stop=entry["stop"]):
            raise DeletionPlanChanged("Removed segment contains new physical data")
        completed.add(entry["segment_id"])
    remaining_plan = {
        _segment_key(segment): segment
        for segment in approved
        if _segment_key(segment) not in completed
    }
    segments = deletion_history_segments(backend, event)
    if remaining_plan.keys() != {_segment_key(segment) for segment in segments}:
        raise DeletionPlanChanged("The physical deletion intervals changed")

    resuming = state == "delete_pending"
    for segment in segments:
        original = remaining_plan[_segment_key(segment)]
        if (segment != original and not (
                resuming and segment["record_count"] == 0
                and all(segment[key] == original[key] for key in original
                        if key not in {"record_count", "measurement_count"}))):
            raise DeletionPlanChanged("The approved segment or history count changed")
        assert_exclusive_scope(backend, segment["physical_entity_id"], segment["start"],
                               segment["stop"], {segment["segment_id"]})

    approved_count = sum(segment["record_count"] for segment in approved)
    total_records = (
        _pending_deletion_record_count(backend, event, approved_count)
        if resuming
        else approved_count
    )
    if state is None:
        _append_deletion_intent(
            backend, event, decision="delete", record_count=total_records, operation_id=operation_id
        )
    evidence = backend.list_ledger_entries_by_operation(operation_id)
    intents = {row["marker"]: row["record_count"] for row in evidence
               if row["record_type"] == "marker"}
    for segment in segments:
        physical_entity_id = segment["physical_entity_id"]
        start = segment["start"]
        stop = segment["stop"]
        if start != stop:
            before = backend.count_records(physical_entity_id, start=start, stop=stop)
            if before != segment["record_count"]:
                raise DeletionPlanChanged("The history changed before interval deletion")
            original_count = approved_by_id[segment["segment_id"]]["record_count"]
            intent = f"deletion_intent:{segment['segment_id']}"
            if intent in intents and intents[intent] != original_count:
                raise DeletionPlanChanged("Deletion intent count mismatch")
            if before == 0 and original_count > 0 and intent not in intents:
                raise DeletionPlanChanged("History disappeared without deletion intent")
            if before:
                if intent in intents:
                    raise DeletionPlanChanged("History remains after a prior deletion intent; review required")
                append_operation_marker(
                    backend, registry_entry_id=str(event["registry_entry_id"]),
                    timeline_event_id=str(event["id"]), operation_id=operation_id,
                    entity_id=str(event["entity_id"]), timestamp=str(event["event_timestamp"]),
                    marker=intent, record_count=original_count,
                )
                backend.delete_records(physical_entity_id, start=start, stop=stop)
            remaining = backend.count_records(physical_entity_id, start=start, stop=stop)
            if remaining != 0:
                raise RuntimeError(
                    f"Deletion verification failed for {physical_entity_id} "
                    f"[{start}, {stop}): {remaining} records remain"
                )
        # Persist exactly one removal marker after each verified interval.
        backend.append_ledger_entry(
            make_ledger_entry(
                registry_entry_id=str(event["registry_entry_id"]),
                timeline_event_id=str(event["id"]),
                operation_id=operation_id,
                segment_id=segment["segment_id"],
                segment_revision=segment["segment_revision"] + 1,
                segment_state="deleted",
                logical_entity_id=segment["logical_entity_id"],
                physical_entity_id=physical_entity_id,
                start=start,
                stop=stop,
                record_count=0,
            )
        )

    _append_deletion_completion(
        backend, event, decision_kind="deleted_delete_complete",
        total_records=total_records, operation_id=operation_id,
    )


def _logical_intervals(events: tuple[TimelineEvent, ...]) -> list[dict[str, str | bool]]:
    """Derive every closed logical ownership segment through these events."""
    if not events:
        return []
    try:
        intervals = closed_ownership_intervals(events)
    except OwnershipTimelineError as err:
        raise ValueError(str(err)) from err
    return [
        {
            "entity_id": item["entity_id"],
            "start": item["start"],
            "stop": str(item["stop"]),
            "baseline": item["baseline"],
        }
        for item in intervals
    ]


def verify_migration_recovery(
    backend: HistoryBackend,
    registry_entry_id: str,
    events: tuple[TimelineEvent, ...],
    journal_entries: tuple[JournalEntry, ...],
) -> None:
    """Check durable legacy migration evidence without inferring ownership.

    Keep the existing recovery requirements until the separately approved
    Journal/write-plan redesign. This function never registers segments.
    """
    revision_ids = {event["id"] for event in events}
    for job in journal_entries:
        if (job["registry_entry_id"] != registry_entry_id
                or job["timeline_event_id"] not in revision_ids
                or not job.get("write_attempts")):
            continue
        operation_id = job.get("operation_id")
        if not operation_id or not job.get("analysis_windows"):
            raise LedgerRecoveryRequired("Missing persisted migration plan")
        evidence = backend.list_ledger_entries_by_operation(operation_id)
        if not any(row["marker"] == "migration_complete" for row in evidence):
            if evidence or job["status"] == "completed":
                raise LedgerRecoveryRequired(f"Prior migration {operation_id} requires recovery before new analysis")
            # The Journal claim alone cannot have modified physical data.
            continue
        for window in job["analysis_windows"]:
            if window["source_records"] and not any(
                    row["segment_id"] == window["segment_id"]
                    and row["segment_revision"] == window["segment_revision"] + 1
                    and row["physical_entity_id"] == job["new_entity_id"]
                    and row["segment_state"] == "normal" for row in evidence):
                raise LedgerRecoveryRequired("Missing Ledger evidence for completed migration")
            if window["unknown_target_records"] and not any(
                    row["segment_id"] == window.get("target_segment_id")
                    and row["segment_revision"] == 1
                    and row["segment_state"] in {"archived", "deleted"} for row in evidence):
                raise LedgerRecoveryRequired("Missing Ledger conflict resolution evidence")


def register_observed_segment(
    backend: HistoryBackend,
    segment: HistorySegment,
    *,
    registry_entry_id: str,
    timeline_event_id: str,
) -> HistorySegment:
    """Materialize one freshly analyzed, untracked Known scope as revision 1.

    Caller must hold the shared history-operation lock, verify recovery and
    revalidate the analysis/lifecycle snapshot immediately before registration.
    This is metadata-only: it does not infer ownership or adopt Unknown data.
    The existing legacy migration/deletion path does not call this helper yet.
    A count/units check detects changes, not identical-count replacement.
    """
    owner = segment["registry_entry_id"]
    alias = segment["physical_entity_id"]
    if (not registry_entry_id or registry_entry_id == "unknown"
            or owner != registry_entry_id
            or classify_ownership(owner, registry_entry_id) != segment["classification"]
            or segment["classification"] != "known"
            or segment["interval_closed"] is not True
            or not alias or segment["logical_entity_id"] != alias
            or not timeline_event_id
            or type(segment["record_count"]) is not int or segment["record_count"] <= 0
            or not isinstance(segment["units"], list)
            or any(not isinstance(unit, str) or not unit for unit in segment["units"])
            or any(segment[key] is not None for key in (
                "segment_id", "segment_revision", "segment_state", "record_id",
                "operation_id", "timeline_event_id", "created_at", "ledger_record_count",
            ))):
        raise ValueError("Expected a fresh untracked Known HistorySegment")
    start, stop = segment["start"], segment["stop"]
    left, right = _history_timestamp_ns(start), _history_timestamp_ns(stop)
    if left >= right:
        raise ValueError("Invalid observed segment bounds")
    sid = observed_segment_id(owner, alias, start, stop)
    expected = make_ledger_entry(
        registry_entry_id=owner, timeline_event_id=timeline_event_id,
        operation_id=evidence_id("observation", sid), logical_entity_id=alias,
        physical_entity_id=alias, start=start, stop=stop,
        record_count=segment["record_count"], segment_id=sid, segment_revision=1,
        segment_state="normal",
    )
    existing = backend.list_ledger_entries_by_segment(sid)
    current = latest_segment_states(existing).get(sid)
    if existing and (len(existing) != 1 or current is None
            or any(existing[0][key] != expected[key] for key in expected if key != "created_at")):
        raise LedgerRecoveryRequired("Observed segment already has conflicting ownership evidence")
    prior = (backend.list_ledger_entries_by_physical(alias)
             + backend.list_ledger_entries_by_logical(alias))
    for row in prior:
        if (row["record_type"] == "segment" and row["segment_id"] != sid
                and _history_timestamp_ns(row["start"]) < right
                and left < _history_timestamp_ns(row["stop"])):
            raise LedgerRecoveryRequired("Observed segment overlaps existing Ledger evidence")
    count, units = backend.count_records_and_units(alias, start=start, stop=stop)
    if count != segment["record_count"] or sorted(units) != sorted(set(segment["units"])):
        raise LedgerRecoveryRequired("Analyzed history changed before registration")
    if current is not None:
        return current
    backend.append_ledger_entry(expected)
    return snapshot_from_entry(expected)


def ensure_ledger(
    backend: HistoryBackend,
    registry_entry_id: str,
    events: tuple[TimelineEvent, ...],
    journal_entries: tuple[JournalEntry, ...],
) -> list[LedgerEntry]:
    """Legacy Timeline-window registration until Worker and deletion are switched.

    Preserve the existing interval identities and workflow in this build.
    """
    if not events:
        return []
    entries = backend.list_ledger_entries(registry_entry_id)
    ordered = tuple(sorted(events, key=lambda item: item["event_timestamp"]))
    states = owner_interval_states(entries, registry_entry_id)
    verify_migration_recovery(backend, registry_entry_id, ordered, journal_entries)

    known_keys = set(states)
    changed = False
    for interval in _logical_intervals(ordered):
        start, stop = str(interval["start"]), str(interval["stop"])
        entity_id = str(interval["entity_id"])
        key = (entity_id, start, stop)
        if key in known_keys:
            continue
        sid = observed_segment_id(registry_entry_id, entity_id, start, stop)
        if backend.list_ledger_entries_by_segment(sid):
            raise LedgerRecoveryRequired("Observed segment already has conflicting ownership evidence")
        record_count = backend.count_records(entity_id, start=start, stop=stop)
        if not record_count:
            continue
        # A previous claim at this physical alias must not be reconstructed.
        prior_rows = (backend.list_ledger_entries_by_physical(entity_id)
                      + backend.list_ledger_entries_by_logical(entity_id))
        for row in prior_rows:
            if (row["record_type"] == "segment" and row["segment_id"] != sid
                    and _history_timestamp_ns(row["start"]) < _history_timestamp_ns(stop)
                    and _history_timestamp_ns(start) < _history_timestamp_ns(row["stop"])):
                raise LedgerRecoveryRequired("Observed interval overlaps existing Ledger evidence")
        containing_event = next((event for event in ordered
                                 if event["event_timestamp"] == stop), ordered[-1])
        append_segment_state(
            backend, registry_entry_id=registry_entry_id,
            timeline_event_id=containing_event["id"],
            operation_id=evidence_id("observation", sid),
            logical_entity_id=entity_id, physical_entity_id=entity_id,
            start=start, stop=stop, record_count=record_count,
            segment_id=sid, segment_revision=1,
        )
        known_keys.add(key)
        changed = True

    return backend.list_ledger_entries(registry_entry_id) if changed else entries


def prepare_deletion_history(
    backend: HistoryBackend,
    event: TimelineEvent,
    lifecycle_events: tuple[TimelineEvent, ...],
    journal_entries: tuple[JournalEntry, ...],
) -> list[DeletionSegment]:
    """Ensure ledger coverage and read the physical deletion plan."""
    ensure_deletion_ledger_entry(backend, event)
    ensure_ledger(
        backend,
        str(event["registry_entry_id"]),
        lifecycle_events,
        journal_entries,
    )
    return deletion_history_segments(backend, event)


def ensure_deletion_history_ledger(
    backend: HistoryBackend,
    event: TimelineEvent,
    lifecycle_events: tuple[TimelineEvent, ...],
    journal_entries: tuple[JournalEntry, ...],
) -> dict[str, str | int]:
    """Ensure ledger coverage and summarize the current deletion plan."""
    return summarize_deletion_segments(
        prepare_deletion_history(backend, event, lifecycle_events, journal_entries)
    )
