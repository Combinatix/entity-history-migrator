"""Lifecycle interval helpers and read-only physical history ownership analysis."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from time import perf_counter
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
    started_at: str
    finished_at: str
    duration_seconds: float
    database_queries: int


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
    history_stop: int | None,
) -> tuple[list[tuple[int, int, str, bool]], set[int]]:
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
    claims: list[tuple[int, int, str, bool]] = []
    uncertain_edges: set[int] = set()
    # Open claims end at the observed monitoring horizon, not the last
    # measurement. A future/unobserved physical point remains Unknown.
    end = _history_timestamp_text(max(
        [*([] if history_stop is None else [history_stop]),
         *(_history_timestamp_ns(stop) for _, stop in coverage)], default=0,
    ))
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
        _, intervals, uncertain = derive_interval_coverage(events)
        for event in events:
            if entity_id in (event.get("entity_id"), event.get("previous_entity_id")):
                uncertain_edges.add(_history_timestamp_ns(event["event_timestamp"]))
        for item in uncertain:
            if item["entity_id"] == entity_id:
                uncertain_edges.update((_history_timestamp_ns(item["start"]),
                                        _history_timestamp_ns(item["stop"])))
        for interval in intervals:
            if interval["entity_id"] != entity_id:
                continue
            closed = interval["stop"] is not None
            if not closed:
                # The legacy helper returns an unpartitioned open interval.
                # This analysis must also exclude gaps in current live history.
                known, uncertain = _partition_closed_interval(
                    entity_id, interval["start"], end, interval["baseline"],
                    coverage, False,
                )
                for item in uncertain:
                    uncertain_edges.update((_history_timestamp_ns(item["start"]),
                                            _history_timestamp_ns(item["stop"])))
            else:
                known = [interval]
            for item in known:
                claims.append((_history_timestamp_ns(item["start"]),
                               _history_timestamp_ns(item["stop"]), owner, closed))
    # Uncertain boundaries may delimit Unknown history but must not split
    # otherwise proven claims of another identity.
    uncertain_edges = {edge for edge in uncertain_edges
                       if not any(a < edge < z for a, z, _, _ in claims)}
    return claims, uncertain_edges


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
    from .ledger import alias_segment_history

    if not entity_id or not registry_entry_id:
        raise ValueError("Entity ID and reference Registry Entry ID are required")
    started = perf_counter()
    result: HistoryAnalysis = {
        "entity_id": entity_id, "registry_entry_id": registry_entry_id, "segments": [],
        "started_at": datetime.now(UTC).isoformat(),
        "finished_at": "", "duration_seconds": 0.0, "database_queries": 0,
    }

    def query(method, *args, **kwargs):
        # Count logical backend read calls. A backend may internally batch
        # a call into more than one database request.
        result["database_queries"] += 1
        return method(*args, **kwargs)

    def finish() -> HistoryAnalysis:
        result["finished_at"] = datetime.now(UTC).isoformat()
        result["duration_seconds"] = perf_counter() - started
        return result

    first, last = query(backend.history_time_bounds_exact, entity_id)
    if (first is None) != (last is None):
        raise ValueError("Incomplete physical history bounds")
    physical_lower = _history_timestamp_ns(first) if first is not None else None
    physical_upper = _history_timestamp_ns(last) + 1 if last is not None else None
    if physical_lower is not None and physical_upper is not None and physical_lower >= physical_upper:
        raise ValueError("Invalid physical history bounds")

    # Ledger existence is independent of the presence of physical data.
    # Reuse the original complete-revision lookup rather than reconstruct it.
    rows, states = alias_segment_history(backend, entity_id, include_logical=True, read=query)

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

    claims, uncertain_edges = _timeline_claims(
        entity_id, lifecycle_groups, monitoring_windows, physical_upper,
    )

    # Use the complete evidence intervals, including empty outer margins.
    # Physical extrema are fallbacks only when no evidence bounds that side.
    # They also let us skip querying wholly empty intervals without changing
    # the bounds of intervals that actually contain records.
    evidence_edges = set(uncertain_edges)
    for left, right in [*blocked, *((a, z) for a, z, _, _ in claims)]:
        evidence_edges.update((left, right))
    if physical_lower is not None:
        evidence_edges.update((physical_lower, physical_upper))
    if not evidence_edges:
        return finish()
    # Do not let physical extrema split a proven interval: they delimit only
    # the outer extent of the sweep, never interior ownership edges.
    lower = min(evidence_edges)
    upper = max(evidence_edges)

    # Keep the original spelling of Timeline/Monitoring boundaries where
    # possible. Existing legacy keys and deterministic observation IDs use
    # those strings. Ledger snapshots retain their own immutable strings.
    boundary_text = {
        _history_timestamp_ns(value): value
        for window in monitoring_windows for value in window
    }
    for facts in lifecycle_groups.values():
        for event in facts:
            if entity_id in (event.get("entity_id"), event.get("previous_entity_id")):
                value = event["event_timestamp"]
                boundary_text[_history_timestamp_ns(value)] = value

    def append_scope(left: int, right: int, owner: str | None,
                     row: HistorySegment | None = None, *,
                     closed: bool | None = None) -> None:
        if left >= right:
            return
        # The legacy analysis retains empty closed Known windows; the Ledger
        # retains every effective non-deleted segment, even after retention.
        keep_empty = row is not None or (owner == registry_entry_id and closed is True)
        if not keep_empty and (physical_lower is None or physical_upper is None
                               or right <= physical_lower or left >= physical_upper):
            return
        start = boundary_text.get(left, _history_timestamp_text(left))
        stop = boundary_text.get(right, _history_timestamp_text(right))
        if row is not None:
            start, stop = row["start"], row["stop"]
        count, units = query(backend.count_records_and_units, entity_id, start=start, stop=stop)
        if type(count) is not int or count < 0:
            raise ValueError("Invalid physical history count")
        if not count and not keep_empty:
            return
        measurements = query(backend.count_measurements, entity_id, start=start, stop=stop) if count else 0
        if type(measurements) is not int or not 0 <= measurements <= count:
            raise ValueError("Invalid physical measurement count")
        segment = (
            dict(row) if row is not None else new_history_segment(
                entity_id, start, stop,
                logical_entity_id=entity_id if owner is not None else None,
                registry_entry_id=owner,
            )
        )
        # Enrich a detached common segment without rewriting Ledger bounds.
        segment.update(
            classification=classify_ownership(owner, registry_entry_id),
            record_count=count, measurement_count=measurements,
            interval_closed=True if row is not None else closed,
            units=sorted(units),
        )
        result["segments"].append(segment)

    def append_untracked(left: int, right: int) -> None:
        if left >= right:
            return
        edges = {left, right}
        edges.update(edge for edge in uncertain_edges if left < edge < right)
        for start, stop in [*blocked, *((a, z) for a, z, _, _ in claims)]:
            if start < right and left < stop:
                edges.update((max(left, start), min(right, stop)))
        ordered = sorted(edges)
        for start, stop in zip(ordered, ordered[1:]):
            excluded = any(a < stop and start < z for a, z in blocked)
            covering = [(owner, closed) for a, z, owner, closed in claims
                        if a <= start and stop <= z]
            owners = {owner for owner, _ in covering}
            owner = next(iter(owners)) if not excluded and len(owners) == 1 else None
            closed = all(flag for _, flag in covering) if owner is not None else None
            # Empty monitoring gaps stay separate. Only legacy closed Known
            # scopes and effective Ledger segments survive a zero count.
            append_scope(start, stop, owner, closed=closed)

    cursor = lower
    for left, right, members in blocks:
        if right <= lower or left >= upper:
            continue
        append_untracked(cursor, min(left, upper))
        if len(members) == 1:
            row = members[0]
            append_scope(left, right, row["registry_entry_id"], row)
        else:
            append_scope(left, right, None)
        cursor = max(cursor, right)
    append_untracked(cursor, upper)
    return finish()
