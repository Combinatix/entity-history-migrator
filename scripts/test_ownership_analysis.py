"""Read-only ownership analysis regressions with a deliberately read-only backend."""

from __future__ import annotations

from uuid import uuid4

from custom_components.entity_history_migrator.migrator.ledger import make_ledger_entry
from custom_components.entity_history_migrator.migrator.ownership import (
    _history_timestamp_ns, _history_timestamp_text, analyze_ownership,
)

ALIAS = "sensor.a"
T0 = "2026-01-01T00:00:00Z"


def t(second):
    return _history_timestamp_text(_history_timestamp_ns(T0) + second * 1_000_000_000)


def event(kind, second, alias=ALIAS, **extra):
    return {"event_type": kind, "event_timestamp": t(second), "entity_id": alias, **extra}


class ReadBackend:
    def __init__(self, points, rows=()):
        self.points = points
        self.rows = list(rows)

    def history_time_bounds_exact(self, entity_id):
        assert entity_id == ALIAS
        if not self.points:
            return None, None
        return _history_timestamp_text(min(self.points)), _history_timestamp_text(max(self.points))

    def list_ledger_entries_by_physical(self, alias):
        return [r for r in self.rows if r["physical_entity_id"] == alias]

    def list_ledger_entries_by_logical(self, alias):
        return [r for r in self.rows if r["logical_entity_id"] == alias]

    def list_ledger_entries_by_segments(self, ids):
        return [r for r in self.rows if r["segment_id"] in ids]

    def count_records_and_units(self, entity_id, *, start, stop):
        assert entity_id == ALIAS
        a, z = _history_timestamp_ns(start), _history_timestamp_ns(stop)
        assert a < z
        return sum(a <= p < z for p in self.points), {"V"} if any(
            a <= p < z for p in self.points) else set()


def row(start, stop, owner, *, alias=ALIAS, original=ALIAS, sid=None,
        revision=1, state="normal", count=1):
    return make_ledger_entry(
        registry_entry_id=owner, timeline_event_id="fixture", operation_id=str(uuid4()),
        logical_entity_id=original, physical_entity_id=alias, start=t(start), stop=t(stop),
        record_count=count, segment_id=sid or str(uuid4()), segment_revision=revision,
        segment_state=state,
    )


def run_tests():
    base = _history_timestamp_ns(T0)
    assert _history_timestamp_ns("2026-01-01T01:00:00.123456789+01:00") == base + 123456789

    def analyze(seconds, *, rows=(), groups=None, windows=(), reference="own", points=None):
        data = points if points is not None else [base + n * 1_000_000_000 for n in seconds]
        backend = ReadBackend(data, rows)
        result = analyze_ownership(ALIAS, reference, backend=backend,
                                   lifecycle_groups=groups or {},
                                   monitoring_windows=[(t(a), t(z)) for a, z in windows])
        assert result["entity_id"] == ALIAS and result["registry_entry_id"] == reference
        scopes = result["segments"]
        assert sum(s["record_count"] for s in scopes) == len(data), result
        assert all(_history_timestamp_ns(a["stop"]) <= _history_timestamp_ns(z["start"])
                   for a, z in zip(scopes, scopes[1:])), result
        assert all(set(s) == {"entity_id", "start", "stop", "classification",
                              "owner_registry_entry_id", "segment_id", "segment_revision",
                              "segment_state", "record_count", "units"} for s in scopes)
        assert all(s["record_count"] > 0 and s["units"] == ["V"] for s in scopes)
        return scopes

    assert analyze([]) == []
    s = analyze([], points=[base + 123456789])
    assert len(s) == 1 and s[0]["classification"] == "unknown"
    assert s[0]["stop"] == "2026-01-01T00:00:00.123456790Z"

    groups = {"foreign": (event("create", 1), event("delete", 3)),
              "own": (event("baseline", 4),)}
    s = analyze(list(range(10)), groups=groups, windows=[(1, 6), (7, 10)])
    assert [(i["classification"], i["record_count"]) for i in s] == [
        ("unknown", 1), ("foreign", 2), ("unknown", 1), ("known", 2),
        ("unknown", 1), ("known", 3)]
    assert all(i["segment_id"] is None for i in s)

    # Ledger authority survives ownership transfer and contradicting Timeline.
    initial = row(1, 4, "foreign", original="sensor.old")
    adopted = row(1, 4, "own", original="sensor.old", sid=initial["segment_id"], revision=2)
    s = analyze([2], rows=[initial, adopted], groups=groups, windows=[(1, 10)])
    assert len(s) == 1 and s[0]["classification"] == "known"
    assert s[0]["segment_id"] == initial["segment_id"] and s[0]["segment_revision"] == 2
    assert (s[0]["start"], s[0]["stop"]) == (t(1), t(4))
    assert analyze([2], rows=[initial, adopted], reference="foreign")[0]["classification"] == "foreign"

    # Moved and deleted claims must never be recreated by Timeline fallback.
    original = row(1, 3, "own")
    moved = row(1, 3, "own", alias="sensor.moved", sid=original["segment_id"], revision=2)
    gone = row(4, 6, "own")
    deleted = row(4, 6, "own", sid=gone["segment_id"], revision=2, state="deleted", count=0)
    own = {"own": (event("create", 0),)}
    s = analyze([1, 4, 6], rows=[original, moved, gone, deleted],
                groups=own, windows=[(0, 10)])
    assert [i["classification"] for i in s] == ["unknown", "unknown", "known"]

    # Original-alias evidence also blocks resurrection if no revision was stored there.
    s = analyze([2], rows=[row(1, 3, "own", alias="sensor.moved")],
                groups=own, windows=[(0, 10)])
    assert s[0]["classification"] == "unknown"

    archived = row(1, 4, "foreign", original="sensor.old", state="archived")
    s = analyze([2], rows=[archived], groups=own, windows=[(0, 10)])
    assert s[0]["classification"] == "foreign" and s[0]["segment_state"] == "archived"
    unknown_archive = row(1, 4, "unknown", original="sensor.old", state="archived")
    s = analyze([2], rows=[unknown_archive], groups=own, windows=[(0, 10)])
    assert s[0]["classification"] == "unknown" and s[0]["segment_id"] == unknown_archive["segment_id"]

    s = analyze([1, 2, 3], rows=[row(1, 3, "own"), row(2, 4, "foreign")])
    assert len(s) == 1 and s[0]["classification"] == "unknown" and s[0]["segment_id"] is None
    s = analyze([2], groups={"own": (event("create", 0),), "foreign": (event("create", 1),)},
                windows=[(0, 10)])
    assert s[0]["classification"] == "unknown"

    # Restored identity does not own its absence interval.
    s = analyze([1, 3, 5], groups={"own": (event("create", 0), event("delete", 2),
                event("restore", 4))}, windows=[(0, 10)])
    assert [i["classification"] for i in s] == ["known", "unknown", "known"]

    class FailedBackend(ReadBackend):
        def count_records_and_units(self, *args, **kwargs):
            raise RuntimeError("query failed")
    try:
        analyze_ownership(ALIAS, "own", backend=FailedBackend([base]), lifecycle_groups={},
                          monitoring_windows=[])
    except RuntimeError as err:
        assert str(err) == "query failed"
    else:
        raise AssertionError("Database failure was converted into a result")
    try:
        analyze([2], rows=[adopted])
    except ValueError:
        pass
    else:
        raise AssertionError("Missing Ledger revision was accepted")
    print("PASS  Read-only ownership analysis: exact bounds, gaps, multiple identities, "
          "Ledger precedence, terminal evidence, overlap, restore, failure and full coverage")
