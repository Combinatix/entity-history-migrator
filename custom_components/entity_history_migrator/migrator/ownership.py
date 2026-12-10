"""Lifecycle interval helpers and read-only physical history ownership analysis."""

from __future__ import annotations

import hashlib
from bisect import bisect_right
from typing import Any, Literal, TYPE_CHECKING, TypedDict

from .segment_model import (
    HistorySegment, classify_ownership, new_history_segment,
    _history_timestamp_ns, _history_timestamp_text,
)

if TYPE_CHECKING:
    from ..backends.base import HistoryBackend, LedgerEntry


class HistoryScope(TypedDict):
    """Existing Journal gap-scope format; not the common segment model.

    Preserve its serialized keys until the separately approved Journal redesign.
    """

    entity_id: str
    start: str
    stop: str
    classification: Literal["known", "unknown", "foreign"]
    owner_registry_entry_id: str | None
    record_count: int | None
    units: list[str]


class HistoryAnalysis(TypedDict):
    """Complete read-only inventory for one physical alias and reference identity."""

    entity_id: str
    registry_entry_id: str
    segments: list[HistorySegment]


class GapCheck(TypedDict):
    """One relevant, bounded candidate within a stable monitoring gap."""

    gap_id: str
    scope_id: str
    registry_entry_id: str
    gap_start: str
    gap_stop: str
    scope: HistoryScope
    status: Literal["unchecked", "checked"]


def monitoring_gap_checks(
    registry_entry_id: str, candidates: list[UnknownInterval],
    coverage: list[tuple[str, str | None]],
) -> list[GapCheck]:
    """Describe only relevant closed gaps; no DB query or ownership claim.

    The gap ID is shared across identities; the check ID also includes the
    evaluated alias, identity and exact intersection. A check of one alias
    or partial interval never establishes coverage of another.
    """
    checks: dict[str, GapCheck] = {}
    for (_, gap_start), (gap_stop, _) in zip(coverage, coverage[1:]):
        if gap_start is None or gap_start >= gap_stop:
            continue
        gap_id = hashlib.sha256(f"{gap_start}|{gap_stop}".encode()).hexdigest()
        for candidate in candidates:
            start = max(gap_start, candidate["start"])
            stop = min(gap_stop, candidate["stop"])
            if start >= stop:
                continue
            entity_id = candidate["entity_id"]
            scope_id = hashlib.sha256(
                f"{gap_id}|{registry_entry_id}|{entity_id}|{start}|{stop}".encode()
            ).hexdigest()
            checks[scope_id] = {
                "gap_id": gap_id, "scope_id": scope_id, "registry_entry_id": registry_entry_id,
                "gap_start": gap_start, "gap_stop": gap_stop, "status": "unchecked",
                "scope": {"entity_id": entity_id, "start": start, "stop": stop,
                          "classification": "unknown", "owner_registry_entry_id": None,
                          "record_count": None, "units": []},
            }
    return list(checks.values())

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

    Coverage is never retroactively invented. For a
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
    first_type = first["event_type"]
    if first_type not in {"create", "baseline"}:
        raise OwnershipTimelineError(
            f"Timeline cannot start with lifecycle event {first_type!r}"
        )
    active_entity_id = None
    active_start = None
    baseline = False

    intervals: list[OwnershipInterval] = []
    unknown: list[UnknownInterval] = []
    coverage = ordered[-1].get("monitoring_windows", [])
    previous_timestamp: str | None = None
    previous_event: dict[str, Any] | None = None

    for event in ordered:
        event_type = str(event["event_type"])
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
                event["previous_entity_id"]
            )
            new_entity_id = str(event["entity_id"])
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
    """Only Known intervals may authorize a DB operation."""
    current, known, _ = derive_interval_coverage(events)
    return current, known


def closed_ownership_intervals(
    events: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> list[OwnershipInterval]:
    """Return only closed ownership intervals for database operations."""
    _, intervals = derive_ownership_intervals(events)
    return [item for item in intervals if item["stop"] is not None]


def _timeline_claims(
    entity_id: str,
    lifecycle_groups: dict[str, tuple[dict[str, Any], ...]],
    monitoring_windows: list[tuple[str, str]],
    history_stop: int,
) -> list[tuple[int, int, str]]:
    """Read proven claims for this alias across identities, including open intervals.

    The caller supplies detached events and a bounded observed monitoring snapshot.
    Normalize timestamps only in this analysis; legacy migration behavior is unchanged.
    """
    coverage = [
        (_history_timestamp_text(_history_timestamp_ns(start)),
         _history_timestamp_text(_history_timestamp_ns(stop)))
        for start, stop in monitoring_windows
    ]
    previous_stop = None
    for start, stop in coverage:
        if start > stop or (previous_stop is not None and start < previous_stop):
            raise ValueError("Invalid observed monitoring coverage")
        previous_stop = stop
    claims: list[tuple[int, int, str]] = []
    end = _history_timestamp_text(history_stop)
    for owner, facts in lifecycle_groups.items():
        if not any(entity_id in (event.get("entity_id"), event.get("previous_entity_id"))
                   for event in facts):
            continue
        events = sorted(
            ({**event, "event_timestamp": _history_timestamp_text(
                _history_timestamp_ns(event["event_timestamp"]))} for event in facts),
            key=lambda event: event["event_timestamp"],
        )
        events[-1]["monitoring_windows"] = coverage
        _, intervals, _ = derive_interval_coverage(events)
        for interval in intervals:
            if interval["entity_id"] != entity_id:
                continue
            if interval["stop"] is None:
                # The legacy helper returns an unpartitioned open interval.
                # This analysis must also exclude gaps in current live history.
                known, _ = _partition_closed_interval(
                    entity_id, interval["start"], end, interval["baseline"],
                    coverage, False,
                )
            else:
                known = [interval]
            for item in known:
                claims.append((_history_timestamp_ns(item["start"]),
                               _history_timestamp_ns(item["stop"]), owner))
    return claims


def analyze_ownership(
    entity_id: str,
    registry_entry_id: str,
    *,
    backend: HistoryBackend,
    lifecycle_groups: dict[str, tuple[dict[str, Any], ...]],
    monitoring_windows: list[tuple[str, str]],
) -> HistoryAnalysis:
    """Describe all physical history of one alias, not a Source/Target decision.

    Effective Ledger snapshots take precedence. Historical physical and original
    alias evidence suppresses Timeline fallback for moved/deleted claims. Then
    monitored Timeline intervals can establish ownership of uncovered records.
    No metadata, history, decisions, or Repairs are changed by this function.
    The two domain inputs have no time filter; dependencies are read-only.
    """
    from .ledger import latest_segment_states

    if not entity_id or not registry_entry_id:
        raise ValueError("Entity ID and reference Registry Entry ID are required")
    result: HistoryAnalysis = {
        "entity_id": entity_id, "registry_entry_id": registry_entry_id, "segments": [],
    }
    first, last = backend.history_time_bounds_exact(entity_id)
    if first is None and last is None:
        return result
    if first is None or last is None:
        raise ValueError("Incomplete physical history bounds")
    lower = _history_timestamp_ns(first)
    upper = _history_timestamp_ns(last) + 1  # Last physical nanosecond is included.
    if lower >= upper:
        raise ValueError("Invalid physical history bounds")

    matching = (
        backend.list_ledger_entries_by_physical(entity_id)
        + backend.list_ledger_entries_by_logical(entity_id)
    )
    ids = {row["segment_id"] for row in matching if row["record_type"] == "segment"}
    rows = backend.list_ledger_entries_by_segments(ids) if ids else []
    states = latest_segment_states(rows)
    if set(states) != ids:
        raise ValueError("Missing complete Ledger segment history")

    def bounds(row: LedgerEntry | HistorySegment) -> tuple[int, int]:
        left, right = _history_timestamp_ns(row["start"]), _history_timestamp_ns(row["stop"])
        if left >= right:
            raise ValueError("Invalid Ledger history bounds")
        return left, right

    # These are exclusion evidence, not live claims. Never resurrect a segment
    # at its old alias simply because the Timeline still describes that alias.
    blocked = [bounds(row) for row in rows
               if row["record_type"] == "segment"
               and entity_id in (row["physical_entity_id"], row["logical_entity_id"])]
    current = sorted(
        ((*(bounds(row)), row) for row in states.values()
         if row["physical_entity_id"] == entity_id and row["segment_state"] != "deleted"),
        key=lambda item: (item[0], item[1], item[2]["segment_id"]),
    )

    # Keep intact Ledger bounds even when retention removed the outer samples.
    # Competing overlapping claims form one ambiguous block, not partial
    # actionable Ledger segments. Adjacent segments stay separate.
    blocks: list[tuple[int, int, list[HistorySegment]]] = []
    for left, right, row in current:
        if blocks and left < blocks[-1][1]:
            old_left, old_right, members = blocks[-1]
            blocks[-1] = (old_left, max(old_right, right), [*members, row])
        else:
            blocks.append((left, right, [row]))

    claims = _timeline_claims(entity_id, lifecycle_groups, monitoring_windows, upper)
    # A missing-data interval is not automatically a monitoring gap. Only
    # closed gaps in observed coverage may bridge untracked Known history.
    gaps = [(_history_timestamp_ns(previous[1]), _history_timestamp_ns(following[0]))
            for previous, following in zip(monitoring_windows, monitoring_windows[1:])
            if _history_timestamp_ns(previous[1]) < _history_timestamp_ns(following[0])]
    gap_starts = [start for start, _ in gaps]
    lifecycle_boundaries = sorted({
        _history_timestamp_ns(event["event_timestamp"])
        for facts in lifecycle_groups.values() for event in facts
        if entity_id in (event.get("entity_id"), event.get("previous_entity_id"))
    })

    def in_monitoring_gap(start: int, stop: int) -> bool:
        index = bisect_right(gap_starts, start) - 1
        return index >= 0 and stop <= gaps[index][1]

    def append_scope(left: int, right: int, owner: str | None,
                     row: HistorySegment | None = None) -> HistorySegment | None:
        if left >= right:
            return None
        start, stop = _history_timestamp_text(left), _history_timestamp_text(right)
        count, units = backend.count_records_and_units(entity_id, start=start, stop=stop)
        if type(count) is not int or count < 0:
            raise ValueError("Invalid physical history count")
        if not count:
            return None
        segment = (
            dict(row) if row is not None else new_history_segment(
                entity_id, start, stop,
                logical_entity_id=entity_id if owner is not None else None,
                registry_entry_id=owner,
            )
        )
        # Enrich a detached common segment. Do not change the Ledger snapshot.
        segment.update(
            start=start, stop=stop,
            classification=classify_ownership(owner, registry_entry_id),
            record_count=count, units=sorted(units),
        )
        result["segments"].append(segment)
        return segment

    def append_untracked(left: int, right: int) -> None:
        if left >= right:
            return
        edges = {left, right}
        for start, stop in [*blocked, *((a, z) for a, z, _ in claims)]:
            if start < right and left < stop:
                edges.update((max(left, start), min(right, stop)))
        ordered = sorted(edges)
        previous: HistorySegment | None = None
        bridge_safe = True
        empty_gap = False
        for start, stop in zip(ordered, ordered[1:]):
            excluded = any(a < stop and start < z for a, z in blocked)
            owners = {owner for a, z, owner in claims if a <= start and stop <= z}
            owner = next(iter(owners)) if not excluded and len(owners) == 1 else None
            segment = append_scope(start, stop, owner)
            if segment is None:
                # A zero-count query is required for every intervening span.
                # Historical Ledger exclusions and competing owners are hard
                # boundaries even when they currently contain no records.
                gap = not owners and in_monitoring_gap(start, stop)
                bridge_safe = bridge_safe and not excluded and (
                    owners == {registry_entry_id} or gap
                )
                empty_gap = empty_gap or gap
                continue
            if (previous is not None and previous["classification"] == "known"
                    and segment["classification"] == "known"
                    and bridge_safe and empty_gap):
                previous_start = _history_timestamp_ns(previous["start"])
                boundary = bisect_right(lifecycle_boundaries, previous_start)
                if (boundary == len(lifecycle_boundaries)
                        or lifecycle_boundaries[boundary] >= stop):
                    # Only virtual, untracked scopes are considered here.
                    # The count/units of every intervening span are known;
                    # no second database pass is needed.
                    previous["stop"] = segment["stop"]
                    previous["record_count"] += segment["record_count"]
                    previous["units"] = sorted(set(previous["units"]) | set(segment["units"]))
                    result["segments"].pop()
                    segment = previous
            previous = segment
            bridge_safe = True
            empty_gap = False

    cursor = lower
    for left, right, members in blocks:
        if right <= lower or left >= upper:
            continue
        append_untracked(cursor, min(left, upper))
        if len(members) == 1:
            row = members[0]
            owner = row["registry_entry_id"]
            append_scope(left, right, owner, row)
        else:
            append_scope(left, right, None)
        cursor = max(cursor, right)
    append_untracked(cursor, upper)
    return result
