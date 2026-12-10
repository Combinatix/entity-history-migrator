"""Shared in-memory history segment model and persistent snapshot validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import re
from typing import Iterable, Literal, TypedDict
from uuid import NAMESPACE_URL, UUID, uuid5


class HistorySegment(TypedDict):
    """One physical history interval, shared by Ledger and Ownership Analysis.

    Ledger metadata is absent for untracked intervals. Observed counts, units
    and relative classification are absent until an actual analysis queries
    them. A recorded count is evidence, never a current physical count.
    """

    physical_entity_id: str
    logical_entity_id: str | None
    registry_entry_id: str | None
    start: str
    stop: str
    segment_id: str | None
    segment_revision: int | None
    segment_state: Literal["normal", "archived", "deleted"] | None
    record_id: str | None
    operation_id: str | None
    timeline_event_id: str | None
    created_at: str | None
    ledger_record_count: int | None
    record_count: int | None
    measurement_count: int | None
    interval_closed: bool | None
    classification: Literal["known", "foreign", "unknown"] | None
    units: list[str] | None


def new_history_segment(
    physical_entity_id: str, start: str, stop: str, *,
    logical_entity_id: str | None = None,
    registry_entry_id: str | None = None,
) -> HistorySegment:
    """Create the common shape without inventing Ledger or observed evidence."""
    return {
        "physical_entity_id": physical_entity_id,
        "logical_entity_id": logical_entity_id,
        "registry_entry_id": registry_entry_id,
        "start": start, "stop": stop,
        "segment_id": None, "segment_revision": None, "segment_state": None,
        "record_id": None, "operation_id": None, "timeline_event_id": None,
        "created_at": None, "ledger_record_count": None,
        "record_count": None, "measurement_count": None, "interval_closed": None,
        "classification": None, "units": None,
    }


def classify_ownership(
    owner: str | None, reference: str,
) -> Literal["known", "foreign", "unknown"]:
    """Classification is relative to the reference, not persisted ownership."""
    return "unknown" if owner is None else "known" if owner == reference else "foreign"


def _history_timestamp_ns(value: str) -> int:
    """Compare UTC lifecycle and physical bounds without float/microsecond loss."""
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})",
        value,
    )
    if match is None:
        raise ValueError(f"Invalid history timestamp: {value!r}")
    whole = datetime.fromisoformat(match[1] + match[3]).astimezone(UTC)
    delta = whole - datetime(1970, 1, 1, tzinfo=UTC)
    return (delta.days * 86400 + delta.seconds) * 1_000_000_000 + int(
        (match[2] or "").ljust(9, "0")
    )


def _history_timestamp_text(value: int) -> str:
    seconds, fraction = divmod(value, 1_000_000_000)
    whole = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
    return f"{whole:%Y-%m-%dT%H:%M:%S}.{fraction:09d}Z"


def segment_record_id(segment_id: str, revision: int) -> str:
    """Stable row identity; never allocate another ID when retrying a revision."""
    if str(UUID(segment_id)) != segment_id:
        raise ValueError("Noncanonical segment UUID")
    if type(revision) is not int or revision < 1:
        raise ValueError("Invalid segment revision")
    return str(uuid5(NAMESPACE_URL, f"ehm:segment-revision:{segment_id}:{revision}"))


def validate_snapshot(row: HistorySegment) -> None:
    if row["segment_id"] is None or row["segment_revision"] is None:
        raise ValueError("Missing Ledger segment identity")
    if row["record_id"] != segment_record_id(row["segment_id"], row["segment_revision"]):
        raise ValueError("Invalid Ledger row identity")
    if row["operation_id"] is None or str(UUID(row["operation_id"])) != row["operation_id"]:
        raise ValueError("Noncanonical operation UUID")
    if _history_timestamp_ns(row["start"]) >= _history_timestamp_ns(row["stop"]):
        raise ValueError("Invalid half-open segment interval")
    if row["created_at"] is None:
        raise ValueError("Missing Ledger write timestamp")
    _history_timestamp_ns(row["created_at"])
    if not row["logical_entity_id"] or not row["physical_entity_id"]:
        raise ValueError("Missing segment alias")
    if row["registry_entry_id"] is not None and not row["registry_entry_id"]:
        raise ValueError("Invalid segment owner")
    if row["segment_state"] not in {"normal", "archived", "deleted"}:
        raise ValueError("Invalid segment state")
    if row["segment_state"] == "normal" and row["registry_entry_id"] is None:
        raise ValueError("Untouched Unknown history is not a Ledger segment")
    if any(row[key] is not None for key in ("record_count", "measurement_count", "interval_closed", "units", "classification")):
        raise ValueError("Observed analysis values are not a persistent Ledger snapshot")
    count = row["ledger_record_count"]
    if type(count) is not int or count < 0:
        raise ValueError("Invalid segment record count")
    if row["segment_state"] == "deleted" and count != 0:
        raise ValueError("Deleted segment must have zero records")


def latest_segment_snapshots(rows: Iterable[HistorySegment]) -> dict[str, HistorySegment]:
    """Resolve complete revision histories before filtering owners or aliases.

    Callers must supply every revision of each requested segment, not a result
    filtered to one historical owner or physical alias. Ambiguous or incomplete
    history fails closed. Duplicate identical rows are harmless; conflicting
    rows for the same revision are not.
    """
    histories: dict[str, dict[int, HistorySegment]] = {}
    for row in rows:
        validate_snapshot(row)
        revisions = histories.setdefault(row["segment_id"], {})
        previous = revisions.get(row["segment_revision"])
        if previous is not None and previous != row:
            raise ValueError("Conflicting snapshots for one segment revision")
        revisions[row["segment_revision"]] = row

    result: dict[str, HistorySegment] = {}
    for sid, revisions in histories.items():
        ordered = sorted(revisions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError("Incomplete segment revision history")
        first = revisions[1]
        previous = first
        for revision in ordered[1:]:
            row = revisions[revision]
            if any(row[key] != first[key] for key in (
                "logical_entity_id", "start", "stop",
            )):
                raise ValueError("Segment origin and bounds are immutable")
            if previous["segment_state"] != "normal":
                raise ValueError("Archived or deleted segment cannot be revived in this model")
            previous = row
        result[sid] = dict(previous)
    return result


def snapshot_from_entry(row: dict) -> HistorySegment:
    """Decode an unchanged backend segment row into the common RAM model.

    Operation markers stay in the backend audit representation. The storage
    sentinel "unknown" is normalized to None only in the common model.
    """
    if row.get("record_type") != "segment":
        raise ValueError("Only a Ledger segment can be decoded as history")
    segment = new_history_segment(
        row["physical_entity_id"], row["start"], row["stop"],
        logical_entity_id=row["logical_entity_id"],
        registry_entry_id=None if row["registry_entry_id"] == "unknown" else row["registry_entry_id"],
    )
    segment.update(
        record_id=row["record_id"],
        segment_id=row["segment_id"],
        segment_revision=row["segment_revision"],
        segment_state=row["segment_state"],
        operation_id=row["operation_id"],
        timeline_event_id=row["timeline_event_id"],
        ledger_record_count=row["record_count"],
        created_at=row["created_at"],
    )
    return segment
