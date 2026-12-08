"""Pure segment snapshot rules for the planned Ledger refactor.

This model has no database or Home Assistant side effects. Integration with
Ledger persistence, Journal write plans and Worker recovery is separate.
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Literal, TypedDict
from uuid import NAMESPACE_URL, UUID, uuid5


class SegmentSnapshot(TypedDict):
    record_id: str
    segment_id: str
    segment_revision: int
    operation_id: str
    timeline_event_id: str
    registry_entry_id: str | None
    logical_entity_id: str
    physical_entity_id: str
    segment_start: str
    segment_stop: str
    segment_state: Literal["normal", "archived", "deleted"]
    record_count: int
    created_at: str


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("Segment timestamps must include an offset")
    return parsed


def segment_record_id(segment_id: str, revision: int) -> str:
    """Stable row identity; never allocate another ID when retrying a revision."""
    if str(UUID(segment_id)) != segment_id:
        raise ValueError("Noncanonical segment UUID")
    if type(revision) is not int or revision < 1:
        raise ValueError("Invalid segment revision")
    return str(uuid5(NAMESPACE_URL, f"ehm:segment-revision:{segment_id}:{revision}"))


def validate_snapshot(row: SegmentSnapshot) -> None:
    if row["record_id"] != segment_record_id(row["segment_id"], row["segment_revision"]):
        raise ValueError("Invalid Ledger row identity")
    if str(UUID(row["operation_id"])) != row["operation_id"]:
        raise ValueError("Noncanonical operation UUID")
    if _timestamp(row["segment_start"]) >= _timestamp(row["segment_stop"]):
        raise ValueError("Invalid half-open segment interval")
    _timestamp(row["created_at"])
    if not row["logical_entity_id"] or not row["physical_entity_id"]:
        raise ValueError("Missing segment alias")
    if row["registry_entry_id"] is not None and not row["registry_entry_id"]:
        raise ValueError("Invalid segment owner")
    if row["segment_state"] not in {"normal", "archived", "deleted"}:
        raise ValueError("Invalid segment state")
    if row["segment_state"] == "normal" and row["registry_entry_id"] is None:
        raise ValueError("Untouched Unknown history is not a Ledger segment")
    count = row["record_count"]
    if type(count) is not int or count < 0:
        raise ValueError("Invalid segment record count")
    if row["segment_state"] == "deleted" and count != 0:
        raise ValueError("Deleted segment must have zero records")


def latest_segment_snapshots(rows: Iterable[SegmentSnapshot]) -> dict[str, SegmentSnapshot]:
    """Resolve complete revision histories before filtering owners or aliases.

    Callers must supply every revision of each requested segment, not a result
    filtered to one historical owner or physical alias. Ambiguous or incomplete
    history fails closed. Duplicate identical rows are harmless; conflicting
    rows for the same revision are not.
    """
    histories: dict[str, dict[int, SegmentSnapshot]] = {}
    for row in rows:
        validate_snapshot(row)
        revisions = histories.setdefault(row["segment_id"], {})
        previous = revisions.get(row["segment_revision"])
        if previous is not None and previous != row:
            raise ValueError("Conflicting snapshots for one segment revision")
        revisions[row["segment_revision"]] = row

    result: dict[str, SegmentSnapshot] = {}
    for sid, revisions in histories.items():
        ordered = sorted(revisions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError("Incomplete segment revision history")
        first = revisions[1]
        previous = first
        for revision in ordered[1:]:
            row = revisions[revision]
            if any(row[key] != first[key] for key in (
                "logical_entity_id", "segment_start", "segment_stop",
            )):
                raise ValueError("Segment origin and bounds are immutable")
            if previous["segment_state"] != "normal":
                raise ValueError("Archived or deleted segment cannot be revived in this model")
            previous = row
        result[sid] = dict(previous)
    return result


def snapshot_from_entry(row: dict) -> SegmentSnapshot:
    """Map the backend interval names and explicit Unknown owner to the model."""
    return {
        "record_id": row["record_id"],
        "segment_id": row["segment_id"],
        "segment_revision": row["segment_revision"],
        "operation_id": row["operation_id"],
        "timeline_event_id": row["timeline_event_id"],
        "registry_entry_id": None if row["registry_entry_id"] == "unknown" else row["registry_entry_id"],
        "logical_entity_id": row["logical_entity_id"],
        "physical_entity_id": row["physical_entity_id"],
        "segment_start": row["start"],
        "segment_stop": row["stop"],
        "segment_state": row["segment_state"],
        "record_count": row["record_count"],
        "created_at": row["created_at"],
    }
