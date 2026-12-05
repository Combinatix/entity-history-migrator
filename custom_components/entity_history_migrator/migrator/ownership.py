"""Pure helpers for deriving proven Entity Registry ownership intervals."""

from __future__ import annotations

from typing import Any, TypedDict

EPOCH = "1970-01-01T00:00:00.000000Z"


class OwnershipInterval(TypedDict):
    """One half-open interval owned by one entity ID."""

    entity_id: str
    start: str
    stop: str | None
    baseline: bool


class OwnershipTimelineError(ValueError):
    """Lifecycle events do not form a continuous ownership history."""


class UnknownInterval(TypedDict):
    """Candidate physical alias and time range; never authorizes a write."""

    entity_id: str
    start: str
    stop: str


def _partition_closed_interval(
    entity_id: str, start: str, stop: str, baseline: bool,
    coverage: list[tuple[str, str | None]], estimated: bool,
    *, target: str | None = None,
) -> tuple[list[OwnershipInterval], list[UnknownInterval]]:
    """Partition an alias interval using only observed monitoring coverage.

    Closed historical intervals before the first recorded session retain their
    legacy interpretation. Coverage is never retroactively invented. For a
    reconciled rename, both endpoint aliases are candidates in its final gap.
    """
    if start >= stop:
        return [], []
    known: list[OwnershipInterval] = []
    unknown: list[UnknownInterval] = []

    def gap(left: str, right: str, *, final: bool = False) -> None:
        if left >= right:
            return
        unknown.append({"entity_id": entity_id, "start": left, "stop": right})
        if final and estimated and target and target != entity_id:
            unknown.append({"entity_id": target, "start": left, "stop": right})

    if not coverage or stop < coverage[0][0]:
        if estimated:
            gap(start, stop, final=True)
        else:
            known.append({"entity_id": entity_id, "start": start, "stop": stop,
                          "baseline": baseline})
        return known, unknown

    cursor = start
    for session_start, session_stop in coverage:
        left = max(start, session_start)
        right = min(stop, session_stop or stop)
        if left >= right:
            continue
        if cursor < left:
            gap(cursor, left)
        left = max(left, cursor)
        if left < right:
            known.append({"entity_id": entity_id, "start": left, "stop": right,
                          "baseline": baseline})
            cursor = right
        if cursor >= stop:
            break
    gap(cursor, stop, final=True)
    return known, unknown


def derive_interval_coverage(
    events: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[str | None, list[OwnershipInterval], list[UnknownInterval]]:
    """Derive closed and current ownership intervals from lifecycle facts.

    A deletion closes an interval. A restore of the same registry entry starts
    a new interval, while retaining the earlier intervals as belonging to the
    same stable identity. The gap while the entity was absent is never owned.
    """
    if not events:
        raise OwnershipTimelineError("Timeline has no lifecycle events")

    ordered = tuple(sorted(events, key=lambda item: str(item["event_timestamp"])))
    first = ordered[0]
    first_type = str(first.get("event_type", "rename"))

    if first_type == "rename":
        active_entity_id = str(first.get("previous_entity_id", first.get("old_entity_id", "")))
        active_start = str(first.get("ownership_start") or EPOCH)
        baseline = first.get("ownership_start") is None
    elif first_type == "delete":
        active_entity_id = str(first.get("entity_id", ""))
        active_start = str(first.get("ownership_start") or EPOCH)
        baseline = False
    elif first_type in {"create", "baseline"}:
        active_entity_id = None
        active_start = None
        baseline = False
    else:
        raise OwnershipTimelineError(
            f"Timeline cannot start with lifecycle event {first_type!r}"
        )

    if first_type not in {"create", "baseline"} and not active_entity_id:
        raise OwnershipTimelineError("Timeline does not identify its initial entity")

    intervals: list[OwnershipInterval] = []
    unknown: list[UnknownInterval] = []
    coverage = ordered[-1].get("monitoring_windows", [])
    previous_timestamp: str | None = None
    previous_event: dict[str, Any] | None = None

    for event in ordered:
        event_type = str(event.get("event_type", "rename"))
        timestamp = str(event["event_timestamp"])

        if previous_timestamp is not None and timestamp < previous_timestamp:
            raise OwnershipTimelineError(
                "Lifecycle timestamps are not chronological"
            )

        if event_type in {"create", "baseline"}:
            if previous_event is not None or active_entity_id is not None:
                raise OwnershipTimelineError("Initial observation is not the first lifecycle event")
            active_entity_id = str(event["entity_id"])
            if not active_entity_id:
                raise OwnershipTimelineError("Initial observation has no entity ID")
            active_start = timestamp
            baseline = event_type == "baseline"

        elif event_type == "rename":
            previous_entity_id = str(
                event.get("previous_entity_id", event.get("old_entity_id", ""))
            )
            new_entity_id = str(event.get("entity_id", event.get("new_entity_id", "")))
            if active_entity_id is None or previous_entity_id != active_entity_id:
                raise OwnershipTimelineError(
                    "Timeline discontinuity: expected current alias "
                    f"{active_entity_id!r}, got rename source {previous_entity_id!r}"
                )
            if active_start > timestamp:
                raise OwnershipTimelineError("Ownership interval starts after rename")
            known, uncertain = _partition_closed_interval(
                active_entity_id, active_start, timestamp, baseline, coverage,
                bool(event.get("boundary_estimated")), target=new_entity_id,
            )
            intervals.extend(known)
            unknown.extend(uncertain)
            active_entity_id = new_entity_id
            active_start = timestamp
            baseline = False

        elif event_type == "delete":
            deleted_entity_id = str(event["entity_id"])
            if active_entity_id != deleted_entity_id:
                raise OwnershipTimelineError(
                    "Timeline deletion does not match the active entity: "
                    f"{deleted_entity_id!r} != {active_entity_id!r}"
                )
            if active_start > timestamp:
                raise OwnershipTimelineError("Ownership interval starts after deletion")
            known, uncertain = _partition_closed_interval(
                active_entity_id, active_start, timestamp, baseline, coverage,
                bool(event.get("boundary_estimated")),
            )
            intervals.extend(known)
            unknown.extend(uncertain)
            active_entity_id = None
            active_start = None
            baseline = False

        elif event_type == "restore":
            restored_entity_id = str(event["entity_id"])
            if active_entity_id is not None:
                raise OwnershipTimelineError(
                    "Restore encountered while an entity ownership interval is active"
                )
            if previous_event is None or str(previous_event.get("event_type")) != "delete":
                raise OwnershipTimelineError(
                    "Restore does not immediately follow a deletion for this registry identity"
                )
            if event.get("boundary_estimated"):
                # During the final unobserved gap the identity could have returned.
                prior = str(previous_event["event_timestamp"])
                ends = [end for _, end in coverage if end is not None and prior <= end <= timestamp]
                gap_start = max([prior, *ends])
                if gap_start < timestamp:
                    aliases = {str(previous_event["entity_id"]), restored_entity_id}
                    unknown.extend({"entity_id": alias, "start": gap_start, "stop": timestamp}
                                   for alias in sorted(aliases))
            active_entity_id = restored_entity_id
            active_start = timestamp
            baseline = False

        else:
            raise OwnershipTimelineError(
                f"Unsupported lifecycle event type: {event_type!r}"
            )

        previous_timestamp = timestamp
        previous_event = event

    if active_entity_id is not None and active_start is not None:
        intervals.append(
            {
                "entity_id": active_entity_id,
                "start": active_start,
                "stop": None,
                "baseline": baseline,
            }
        )

    return active_entity_id, intervals, unknown


def derive_ownership_intervals(
    events: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[str | None, list[OwnershipInterval]]:
    """Compatibility view: only Known intervals may authorize a DB operation."""
    current, known, _ = derive_interval_coverage(events)
    return current, known


def closed_ownership_intervals(
    events: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> list[OwnershipInterval]:
    """Return only closed ownership intervals for database operations."""
    _, intervals = derive_ownership_intervals(events)
    return [item for item in intervals if item["stop"] is not None]
