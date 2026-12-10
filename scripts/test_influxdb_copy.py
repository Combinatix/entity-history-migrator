"""Opt-in InfluxDB COPY/DELETE regression in an empty disposable bucket.

Run in the native HA test dependency environment. Never run on production.
The fixture is left for inspection; no automatic bucket deletion.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
from uuid import uuid4
import sys

from influxdb_client import Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.entity_history_migrator.backends.influxdb_flux import (
    InfluxDBFluxBackend, _delete_bounds, _flux_string,
)

from custom_components.entity_history_migrator.diagnostics_tests import _analyze_and_verify
from custom_components.entity_history_migrator.migrator.ownership import (
    _history_timestamp_text,
)

from custom_components.entity_history_migrator.migrator.ledger import (
    append_segment_state, latest_segment_states, append_operation_marker,
)

_RESERVED = {"result", "table", "_start", "_stop", "_time", "_measurement",
             "_field", "_value", "ehm_test_ns"}


def snapshot(client, settings):
    """Compare field records with exact nanosecond time and the full tag set."""
    query = (
        f'from(bucket: {_flux_string(settings["bucket"])})\n'
        '  |> range(start: time(v: -9223372036854775806), stop: time(v: 9223372036854775807))\n'
        '  |> map(fn: (r) => ({r with ehm_test_ns: uint(v: r._time)}))'
    )
    result = Counter()
    for record in client.query_api().query_stream(query, org=settings["organization"]):
        values = record.values
        tags = tuple(sorted((key, value) for key, value in values.items()
                            if key not in _RESERVED and value is not None))
        value = values["_value"]
        result[(values["_measurement"], int(values["ehm_test_ns"]), tags,
                values["_field"], type(value).__name__, value)] += 1
    return result


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-disposable-bucket", action="store_true")
    args = parser.parse_args()
    settings = {
        "url": os.environ["EHM_TEST_URL"], "organization": os.environ["EHM_TEST_ORG"],
        "bucket": os.environ["EHM_TEST_BUCKET"], "token": os.environ["EHM_TEST_TOKEN"],
        "verify_ssl": os.environ.get("EHM_TEST_VERIFY_SSL", "true").lower() != "false",
    }
    require(args.confirm_disposable_bucket and settings["bucket"].startswith("ehm_test_"),
            "Require an explicitly confirmed disposable ehm_test_ bucket")
    require(_delete_bounds("2026-01-01T01:00:00+01:00", "2026-01-01T00:00:01Z")
            == ("2026-01-01T00:00:00.000000000Z", "2026-01-01T00:00:00.999999999Z"),
            "DELETE whole-second boundary conversion differs")
    require(_delete_bounds("2026-01-01T00:00:00Z", "2026-01-01T00:00:00.123456789Z")[1]
            == "2026-01-01T00:00:00.123456788Z",
            "DELETE fractional boundary conversion differs")
    backend = InfluxDBFluxBackend(settings)
    client = backend._new_client()
    try:
        # Empty bucket check uses the complete timestamp range, no writes yet.
        query = (
            f'from(bucket: {_flux_string(settings["bucket"])})\n'
            '  |> range(start: time(v: -9223372036854775806), stop: time(v: 9223372036854775807))\n'
            '  |> limit(n: 1)'
        )
        require(not any(table.records for table in client.query_api().query(
            query, org=settings["organization"])), "Bucket is not empty; refusing test")
        start = (datetime.now(UTC) - timedelta(minutes=1)).replace(microsecond=0)
        stop = start + timedelta(seconds=10)
        ns = int(start.timestamp()) * 1_000_000_000
        # Same time/field keys, different additional tags, multiple measurements,
        # string, signed integer, float and boolean fields; exact ns timestamps.
        points = []
        expected = Counter()
        for measurement, timestamp, entity, channel, value in (
            ("V", ns - 1, "source", "a", 0.25),  # before start
            ("V", ns, "source", "a", 0.75),  # start included
            ("V", ns + 123, "source", "a", 1.25),
            ("V", ns + 123, "source", "b", 2.5),
            ("mV", ns + 987, "source", "a", 1250.0),
            ("V", ns + 9_999_999_999, "source", "a", 3.25),  # final included ns
            ("V", ns + 10_000_000_000, "source", "a", 3.75),  # stop excluded
            ("V", ns + 10_000_000_001, "source", "a", 4.0),  # after stop
            ("V", ns + 123, "unrelated", "a", 4.5),
        ):
            tags = {"domain": "sensor", "entity_id": entity, "channel": channel,
                    "fixture": "ehm_copy"}
            fields = {"value": value, "name": "sample", "sequence": 7, "available": True}
            point = Point(measurement).time(timestamp, WritePrecision.NS)
            for key, tag in tags.items():
                point.tag(key, tag)
            for key, field_value in fields.items():
                point.field(key, field_value)
                expected[(measurement, timestamp, tuple(sorted(tags.items())),
                          key, type(field_value).__name__, field_value)] += 1
            points.append(point)
        client.write_api(write_options=SYNCHRONOUS).write(
            bucket=settings["bucket"], org=settings["organization"], record=points,
            write_precision=WritePrecision.NS,
        )
        before = snapshot(client, settings)
        require(before == expected, "Fixture roundtrip differs; no COPY/DELETE attempted")
        source = Counter()
        target = Counter()
        for row, count in before.items():
            measurement, timestamp, tags, field, value_type, value = row
            tag_map = dict(tags)
            if tag_map["entity_id"] == "source" and ns <= timestamp < ns + 10_000_000_000:
                source[row] += count
                tag_map["entity_id"] = "target"
                target[(measurement, timestamp, tuple(sorted(tag_map.items())),
                        field, value_type, value)] += count
        for _ in range(2):
            backend.copy_records("sensor.source", "sensor.target",
                                 start=start.isoformat(), stop=stop.isoformat())
            require(snapshot(client, settings) == before + target,
                    "COPY content or unrelated history differs; no DELETE attempted")
        print(f"PASS COPY and idempotent retry: {sum(target.values())} exact field records")
        # Only the test's own verified source window may now be deleted.
        backend.delete_records("sensor.source", start=start.isoformat(), stop=stop.isoformat())
        actual = snapshot(client, settings)
        wanted = before + target - source
        require(actual == wanted,
                f"DELETE scope or retained content differs; missing={wanted - actual!r}; extra={actual - wanted!r}")
        print("PASS bounded DELETE and preservation of all other fixture records")

        # Verify actual segment and operation lookup using this disposable bucket.
        backend.ha_instance_id = "a" * 32
        require(backend.initialize_ledger(True), "Ledger initialization failed")
        require(not backend.initialize_ledger(False), "Ledger initialized twice")
        segment_id, operation_id = str(uuid4()), str(uuid4())
        common = dict(
            backend=backend, timeline_event_id="fixture", logical_entity_id="sensor.source",
            physical_entity_id="sensor.target", start=start.isoformat(), stop=stop.isoformat(),
            record_count=sum(target.values()), segment_id=segment_id,
        )
        append_segment_state(**common, registry_entry_id="owner-a",
                             operation_id=str(uuid4()), segment_revision=1)
        append_segment_state(**common, registry_entry_id="owner-b",
                             operation_id=operation_id, segment_revision=2)
        append_segment_state(**common, registry_entry_id="owner-b",
                             operation_id=operation_id, segment_revision=2)
        rows = backend.list_ledger_entries_by_segment(segment_id)
        require(len(rows) == 2, "Ledger retry produced a duplicate snapshot")
        require(latest_segment_states(rows)[segment_id]["registry_entry_id"] == "owner-b",
                "Latest segment revision is wrong")
        require(latest_segment_states(backend.list_ledger_entries("owner-a"))[segment_id]["registry_entry_id"] == "owner-b",
                "Previous owner lookup did not include complete revision history")
        require(len(backend.list_ledger_entries_by_operation(operation_id)) == 1,
                "Operation lookup failed")
        require(len(backend.list_ledger_entries_by_physical("sensor.target")) == 2,
                "Physical alias lookup failed")
        require(len(backend.list_ledger_entries_by_logical("sensor.source")) == 2,
                "Logical alias lookup failed")
        require(len(backend.list_ledger_entries_by_segments({segment_id, str(uuid4())})) == 2,
                "Batched segment lookup did not retain complete revisions")
        print("PASS actual Ledger initialization, revision persistence, idempotency and cross-owner lookup")
        # Analysis is read-only and must preserve nanosecond boundaries and whole segments.
        before_analysis = snapshot(client, settings)
        require(backend.history_time_bounds_exact("sensor.source") ==
                (_history_timestamp_text(ns - 1), _history_timestamp_text(ns + 10_000_000_001)),
                "Exact physical history bounds lost nanoseconds")
        analysis = _analyze_and_verify("sensor.target", "owner-b", backend=backend,
                                       lifecycle_groups={}, monitoring_windows=[])
        # Verify the full-alias count against the independently read raw fixture.
        for alias, expected_count in (("target", sum(target.values())),
                                      ("source", 12), ("unrelated", 4), ("absent", 0)):
            require(backend.count_all_records(f"sensor.{alias}") == expected_count,
                    "Independent full-history count disagrees with raw fixture")
        require(analysis["verification"] == {
            "database_record_count_before": sum(target.values()),
            "database_record_count": sum(target.values()),
            "oa_record_count": sum(target.values()), "difference": 0,
            "status": "pass", "passed": True,
        }, "Independent OA verification disagrees with raw fixture")
        scopes = analysis["segments"]
        require(len(scopes) == 1 and scopes[0]["classification"] == "known"
                and scopes[0]["segment_id"] == segment_id and scopes[0]["segment_revision"] == 2
                and scopes[0]["physical_entity_id"] == "sensor.target"
                and scopes[0]["logical_entity_id"] == "sensor.source"
                and scopes[0]["registry_entry_id"] == "owner-b"
                and scopes[0]["ledger_record_count"] == sum(target.values())
                and scopes[0]["record_count"] == sum(target.values())
                and scopes[0]["measurement_count"] == backend.count_measurements(
                    "sensor.target", start=scopes[0]["start"], stop=scopes[0]["stop"])
                and scopes[0]["interval_closed"] is True
                and set(scopes[0]["units"]) == {"V", "mV"},
                "Physical ownership analysis failed to resolve latest Ledger revision")
        source_analysis = _analyze_and_verify("sensor.source", "owner-b", backend=backend,
                                              lifecycle_groups={}, monitoring_windows=[])
        require(source_analysis["verification"]["passed"],
                "Independent verification missed retained boundary records")
        empty_analysis = _analyze_and_verify("sensor.absent", "owner-b", backend=backend,
                                             lifecycle_groups={}, monitoring_windows=[])
        require(empty_analysis["verification"]["passed"]
                and empty_analysis["verification"]["database_record_count"] == 0,
                "Empty alias must verify against an independent zero count")
        require(sum(scope["record_count"] for scope in source_analysis["segments"]) == 12
                and all(scope["classification"] == "unknown" for scope in source_analysis["segments"]),
                "Physical ownership analysis missed retained boundary records")
        ledger_snapshot = latest_segment_states(rows)[segment_id]
        require((scopes[0]["start"], scopes[0]["stop"]) == (ledger_snapshot["start"], ledger_snapshot["stop"]),
                "Analysis rewrote the persisted Ledger boundary strings")
        require(analysis["database_queries"] >= 5 and analysis["duration_seconds"] >= 0
                and analysis["started_at"] and analysis["finished_at"],
                "Analysis performance diagnostics missing")
        require(set(ledger_snapshot) == set(scopes[0]) and ledger_snapshot["record_count"] is None
                and ledger_snapshot["classification"] is None and ledger_snapshot["units"] is None,
                "Ledger and analysis must share the same segment shape without fabricating observations")
        require(snapshot(client, settings) == before_analysis, "Ownership analysis modified database")
        print("PASS exact ownership bounds, field counts, Ledger authority and read-only database verification")
        # Another instance's Ledger and all entity records must survive reset.
        other = InfluxDBFluxBackend(settings, "b" * 32)
        require(other.initialize_ledger(True), "Other Ledger fixture initialization failed")
        old = InfluxDBFluxBackend(settings, "c" * 32)
        client.write_api(write_options=SYNCHRONOUS).write(
            bucket=settings["bucket"], org=settings["organization"],
            record=Point(old.ledger_measurement).tag("kind", "initialized")
                  .field("initialized", 1).time(datetime.now(UTC)),
        )
        require(old.ledger_schema_version() == 1, "Legacy Ledger schema detection failed")
        old_export = old.export_ledger()
        require(old.ledger_export_matches(old_export), "Legacy Ledger export unstable")
        old.reset_ledger(old_export)
        require(old.ledger_schema_version() is None, "Legacy Ledger reset failed")

        pending_id = str(uuid4())
        marker = dict(backend=backend, registry_entry_id="owner-b", timeline_event_id="fixture",
                      operation_id=pending_id, entity_id="sensor.target", timestamp=start.isoformat())
        append_operation_marker(**marker, marker="migration_started", record_count=1)
        try:
            backend.reset_ledger(backend.export_ledger())
        except ValueError:
            pass
        else:
            raise RuntimeError("Reset accepted unfinished migration")
        append_operation_marker(**marker, marker="migration_complete")
        export = backend.export_ledger()
        require(backend.ledger_export_matches(export), "Ledger export does not match stored metadata")
        require(sum(backend._ledger_csv_records(export).values()) == 5,
                "Ledger export is missing initialization, revisions or operation markers")
        before_reset = snapshot(client, settings)
        wanted_after_reset = Counter({row: count for row, count in before_reset.items()
                                      if row[0] != backend.ledger_measurement})
        backend.reset_ledger(export)
        require(snapshot(client, settings) == wanted_after_reset,
                "Scoped Ledger reset changed entity history or other Ledger")
        require(backend.ledger_schema_version() is None, "Ledger remains after reset")
        require(other.ledger_schema_version() == 2, "Other instance Ledger changed")
        require(backend.initialize_ledger(True), "Clean Ledger recreation failed")
        print("PASS legacy schema detection, annotated Ledger export, pending-operation guard, exact measurement reset and clean recreation")
    finally:
        client.close()


if __name__ == "__main__":
    main()
