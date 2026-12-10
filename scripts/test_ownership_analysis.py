"""Read-only ownership analysis regressions with a deliberately read-only backend."""

from __future__ import annotations

from uuid import uuid4

from custom_components.entity_history_migrator.migrator.ledger import (
    LedgerRecoveryRequired, make_ledger_entry, latest_segment_states,
    register_observed_segment, verify_migration_recovery,
)
from custom_components.entity_history_migrator.migrator.segment_model import HistorySegment
from custom_components.entity_history_migrator.migrator.ownership import (
    _history_timestamp_ns, _history_timestamp_text, analyze_ownership,
    closed_ownership_intervals,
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
        self.count_queries = 0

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
        self.count_queries += 1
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
        assert _history_timestamp_ns(result["started_at"]) <= _history_timestamp_ns(result["finished_at"])
        assert result["duration_seconds"] >= 0
        assert type(result["database_queries"]) is int and result["database_queries"] >= 1
        assert result["database_queries"] == (
            1 if not data else 3 + backend.count_queries + int(bool(rows))
        )
        scopes = result["segments"]
        assert sum(s["record_count"] for s in scopes) == len(data), result
        assert all(_history_timestamp_ns(a["stop"]) <= _history_timestamp_ns(z["start"])
                   for a, z in zip(scopes, scopes[1:])), result
        assert all(set(s) == set(HistorySegment.__annotations__) for s in scopes)
        assert all(s["physical_entity_id"] == ALIAS for s in scopes)
        assert all(s["ledger_record_count"] is None for s in scopes if s["segment_id"] is None)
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
    assert all(i["logical_entity_id"] == (None if i["classification"] == "unknown" else ALIAS)
               for i in s)
    assert [i["registry_entry_id"] for i in s] == [None, "foreign", None, "own", None, "own"]

    # Preserve complete ownership intervals on both sides of empty gaps.
    live = {"own": (event("create", 0),)}
    s = analyze([1, 2, 7, 8], groups=live, windows=[(0, 3), (6, 10)])
    assert [(i["start"], i["stop"], i["record_count"]) for i in s] == [
        (t(0), t(3), 2), (t(6), t(10), 2)]
    assert all(i["segment_id"] is None for i in s)
    s = analyze([1, 4, 7], groups=live, windows=[(0, 3), (6, 10)])
    assert [i["classification"] for i in s] == ["known", "unknown", "known"]
    s = analyze([1, 9], groups=live, windows=[(0, 3), (4, 5), (8, 10)])
    assert [(i["start"], i["stop"], i["record_count"]) for i in s] == [
        (t(0), t(3), 1), (t(8), t(10), 1)]
    # An empty session is omitted, not allowed to merge its neighbors.
    # Do not bridge explicit Delete/Restore, foreign lifecycle evidence,
    # historical Ledger exclusions, or a separately registered segment.
    restored = {"own": (event("create", 0), event("delete", 3), event("restore", 6))}
    assert len(analyze([1, 7], groups=restored, windows=[(0, 3), (6, 10)])) == 2
    competing = {**live, "other": (event("create", 4), event("delete", 5))}
    assert len(analyze([1, 7], groups=competing, windows=[(0, 3), (6, 10)])) == 2
    moved_gap = row(4, 5, "own", alias="sensor.moved", original=ALIAS)
    assert len(analyze([1, 7], groups=live, rows=[moved_gap],
                       windows=[(0, 3), (6, 10)])) == 2
    tracked = row(0, 3, "own")
    s = analyze([1, 7], groups=live, rows=[tracked], windows=[(0, 3), (6, 10)])
    assert len(s) == 2 and s[0]["segment_id"] == tracked["segment_id"]
    assert s[0]["start"] == t(0) and s[0]["stop"] == t(3)

    # A closed Known interval must match the legacy full window, even
    # when the first and last samples lie far inside it.
    closed = (event("baseline", 0), event("rename", 10, "sensor.b", previous_entity_id=ALIAS))
    coverage = [(t(0), t(3)), (t(6), t(12))]
    legacy = closed_ownership_intervals((*closed[:-1], {**closed[-1], "monitoring_windows": coverage}))
    s = analyze([1, 7], groups={"own": closed}, windows=[(0, 3), (6, 12)])
    assert [(i["start"], i["stop"]) for i in s] == [(i["start"], i["stop"]) for i in legacy]
    assert [i["record_count"] for i in s] == [1, 1]
    # Pre-baseline begins with the first actual record, while a bounded
    # monitoring gap retains both boundaries even if the last point is inside.
    s = analyze([1, 5, 7], groups={"own": (event("baseline", 4),)}, windows=[(0, 6), (9, 12)])
    assert [(i["start"], i["stop"], i["classification"]) for i in s] == [
        (t(1), t(4), "unknown"), (t(4), t(6), "known"), (t(6), t(9), "unknown")]
    # Unknown tail without a subsequent evidence boundary uses last + 1 ns.
    s = analyze([1, 7], groups=live, windows=[(0, 3)])
    assert s[-1]["classification"] == "unknown" and s[-1]["start"] == t(3)
    assert s[-1]["stop"] == _history_timestamp_text(base + 7_000_000_001)
    # A protected Ledger interval partitions the claim, not a physical
    # first/last timestamp. Preserve the exact original serialized bounds.
    old_text = {**row(2, 4, "own"), "start": "2026-01-01T00:00:02+00:00",
                "stop": "2026-01-01T00:00:04+00:00"}
    s = analyze([1, 3, 5], rows=[old_text], groups=live, windows=[(0, 10)])
    assert len(s) == 3 and s[1]["start"] == old_text["start"] and s[1]["stop"] == old_text["stop"]
    assert s[0]["start"] == t(0) and s[2]["stop"] == t(10)
    # Count the physical partitions once and retain the separate gaps.
    class RegistrationBackend(ReadBackend):
        def list_ledger_entries_by_segment(self, sid):
            return self.list_ledger_entries_by_segments({sid})

        def list_ledger_entries_by_operation(self, op):
            return [r for r in self.rows if r["operation_id"] == op]

        def append_ledger_entry(self, entry):
            self.rows.append(dict(entry))

    backend = RegistrationBackend([base + n * 1_000_000_000 for n in (1, 7)])
    args = {"backend": backend, "lifecycle_groups": live,
            "monitoring_windows": [(t(0), t(3)), (t(6), t(10))]}
    result = analyze_ownership(ALIAS, "own", **args)
    observed = result["segments"][0]
    assert len(result["segments"]) == 2
    assert backend.count_queries == 3 and result["database_queries"] == 6 and not backend.rows
    def register(segment):
        return register_observed_segment(backend, segment, registry_entry_id="own",
                                         timeline_event_id="fixture")

    def rejects_registration(segment):
        before = list(backend.rows)
        try:
            register(segment)
        except (ValueError, LedgerRecoveryRequired):
            pass
        else:
            raise AssertionError("Unsafe observed registration accepted")
        assert backend.rows == before

    rejects_registration({**observed, "classification": "unknown", "registry_entry_id": None})
    rejects_registration({**observed, "classification": "foreign", "registry_entry_id": "other"})
    backend.points.append(base + 2_000_000_000)
    rejects_registration(observed)
    backend.points.pop()
    backend.rows.append(row(1, 2, "own", alias="sensor.moved", original=ALIAS))
    rejects_registration(observed)
    backend.rows.clear()
    saved = register(observed)
    assert saved["segment_revision"] == 1 and saved["ledger_record_count"] == 1
    assert saved["record_count"] is None and saved["classification"] is None
    assert register(observed) == saved and len(backend.rows) == 1
    assert observed["segment_id"] is None
    rejects_registration({**observed, "record_count": 3})
    rejects_registration({**observed, "start": t(1)})
    # A new read sees the exact persisted whole segment.
    found = analyze_ownership(ALIAS, "own", **args)["segments"]
    assert len(found) == 2 and found[0]["segment_id"] == saved["segment_id"]

    # Original timestamp spellings keep legacy keys stable in the normal
    # UTC ISO format used by HA lifecycle events.
    old_start = "2026-01-01T00:00:00+00:00"
    old_stop = "2026-01-01T00:00:03+00:00"
    facts = ({**event("baseline", 0), "event_timestamp": old_start},
             {**event("rename", 3, "sensor.b", previous_entity_id=ALIAS),
              "event_timestamp": old_stop})
    compatible = analyze_ownership(ALIAS, "own", backend=ReadBackend([base + 1_000_000_000]),
        lifecycle_groups={"own": facts}, monitoring_windows=[(old_start, old_stop)])["segments"]
    assert len(compatible) == 1
    assert (compatible[0]["start"], compatible[0]["stop"]) == (old_start, old_stop)

    # Extracted recovery check still blocks incomplete prior writes.
    op = str(uuid4())
    events = ({"id": "fixture"},)
    jobs = ({"registry_entry_id": "own", "timeline_event_id": "fixture",
             "write_attempts": 1, "operation_id": op, "status": "completed",
             "analysis_windows": [{"source_records": 2, "unknown_target_records": 0,
                                    "segment_id": saved["segment_id"], "segment_revision": 1}],
             "new_entity_id": "sensor.b"},)
    try:
        verify_migration_recovery(backend, "own", events, jobs)
    except LedgerRecoveryRequired:
        pass
    else:
        raise AssertionError("Missing prior migration evidence accepted")
    assert len(backend.rows) == 1

    # Ledger authority survives ownership transfer and contradicting Timeline.
    initial = row(1, 4, "foreign", original="sensor.old")
    adopted = row(1, 4, "own", original="sensor.old", sid=initial["segment_id"], revision=2, count=3)
    ledger_snapshot = latest_segment_states([initial, adopted])[initial["segment_id"]]
    s = analyze([2], rows=[initial, adopted], groups=groups, windows=[(1, 10)])
    assert len(s) == 1 and s[0]["classification"] == "known"
    assert s[0]["segment_id"] == initial["segment_id"] and s[0]["segment_revision"] == 2
    assert (s[0]["start"], s[0]["stop"]) == (t(1), t(4))
    assert set(s[0]) == set(ledger_snapshot) == set(HistorySegment.__annotations__)
    assert s[0]["logical_entity_id"] == "sensor.old" and s[0]["registry_entry_id"] == "own"
    assert s[0]["ledger_record_count"] == 3 and s[0]["record_count"] == 1
    assert ledger_snapshot["record_count"] is None and ledger_snapshot["units"] is None
    assert ledger_snapshot["classification"] is None
    for key in ("record_id", "operation_id", "timeline_event_id", "created_at", "ledger_record_count"):
        assert s[0][key] == ledger_snapshot[key]
    assert adopted["record_count"] == 3 and "ledger_record_count" not in adopted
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
    assert s[0]["registry_entry_id"] is None and s[0]["logical_entity_id"] == "sensor.old"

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
