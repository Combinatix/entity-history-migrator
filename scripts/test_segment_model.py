"""Isolated checks for the shared segment model and Ledger snapshots."""

from __future__ import annotations

import runpy
from pathlib import Path
from uuid import uuid4


def run_tests(component: Path) -> None:
    model = runpy.run_path(str(component / "migrator" / "segment_model.py"))
    latest = model["latest_segment_snapshots"]
    row_id = model["segment_record_id"]
    sid = str(uuid4())
    raw = {
        "record_type": "segment", "marker": "",
        "record_id": row_id(sid, 1), "segment_id": sid, "segment_revision": 1,
        "operation_id": str(uuid4()), "timeline_event_id": "rename-a",
        "registry_entry_id": "owner-a", "logical_entity_id": "sensor.a",
        "physical_entity_id": "sensor.a", "start": "2026-12-01T00:00:00+00:00",
        "stop": "2026-12-02T00:00:00+00:00", "segment_state": "normal",
        "record_count": 14, "created_at": "2026-12-02T00:00:00+00:00",
    }
    initial = model["snapshot_from_entry"](raw)
    assert set(initial) == set(model["HistorySegment"].__annotations__)
    assert initial["ledger_record_count"] == 14 and initial["record_count"] is None
    assert initial["classification"] is None and initial["units"] is None
    assert "ledger_record_count" not in raw and raw["record_count"] == 14
    assert model["snapshot_from_entry"]({**raw, "registry_entry_id": "unknown"})["registry_entry_id"] is None

    def revision(n, **changes):
        return {**initial, "record_id": row_id(sid, n), "segment_revision": n,
                "operation_id": str(uuid4()), **changes}

    def rejects(rows):
        try:
            latest(rows)
        except ValueError:
            return
        raise AssertionError("Invalid revision history accepted")

    moved = revision(2, physical_entity_id="sensor.b",
                     created_at="2026-12-01T23:59:59+00:00")
    transferred = revision(3, physical_entity_id="sensor.b", registry_entry_id="owner-b",
                           created_at=moved["created_at"])
    # Clock rollback, identical clock timestamps, shuffled input and retry.
    assert latest([transferred, initial, moved, moved])[sid] == transferred
    assert not [row for row in latest([initial, moved, transferred]).values()
                if row["registry_entry_id"] == "owner-a"]
    assert not [row for row in latest([initial, moved]).values()
                if row["physical_entity_id"] == "sensor.a"]
    rejects([moved])
    rejects([initial, transferred])
    rejects([initial, moved, {**moved, "ledger_record_count": 15}])
    rejects([initial, revision(2, stop="2026-12-03T00:00:00+00:00")])
    rejects([initial, revision(2, logical_entity_id="sensor.other")])
    tiny = {**initial, "start": "2026-12-01T00:00:00.000000001Z",
            "stop": "2026-12-01T00:00:00.000000002Z"}
    assert latest([tiny])[sid] == tiny
    rejects([{**tiny, "stop": "2026-12-01T01:00:00.000000001+01:00"}])
    rejects([{**initial, "registry_entry_id": None}])
    rejects([{**initial, "ledger_record_count": -1}])
    rejects([{**initial, "record_count": 14}])
    rejects([{**initial, "measurement_count": 1}])
    rejects([{**initial, "interval_closed": True}])
    rejects([{**initial, "record_id": str(uuid4())}])
    archived = revision(2, segment_state="archived", physical_entity_id="sensor.archive")
    deleted = revision(2, segment_state="deleted", ledger_record_count=0)
    assert latest([initial, archived])[sid] == archived
    assert latest([initial, deleted])[sid] == deleted
    rejects([initial, archived, transferred])
    rejects([initial, deleted, transferred])
    rejects([initial, revision(2, segment_state="deleted")])
    second_id = str(uuid4())
    second = {**initial, "segment_id": second_id, "record_id": row_id(second_id, 1),
              "start": initial["stop"], "stop": "2026-12-03T00:00:00+00:00"}
    assert len(latest([initial, moved, second])) == 2
    print("PASS  Segment snapshot revisions, immutable bounds, owner/location changes and fail-closed validation")


if __name__ == "__main__":
    run_tests(Path(__file__).resolve().parents[1] / "custom_components" / "entity_history_migrator")
