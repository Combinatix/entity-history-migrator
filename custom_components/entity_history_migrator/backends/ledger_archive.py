"""Temporary development-only archive of the exact EHM Ledger measurement."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import json
import re

SOURCE = "_entity_history_migrator_meta"
TAGS = frozenset({
    "registry_entry_id", "record_id", "kind", "timeline_event_id",
    "operation_id", "logical_entity_id", "physical_entity_id",
    "segment_start", "segment_stop", "created_at",
})
COLUMNS = frozenset({
    "result", "table", "_start", "_stop", "_time", "_field",
    "_measurement", "_value", "_archive_ns",
})
# The full supported InfluxDB nanosecond time range, not a recent time window.
MIN_NS = -9223372036854775806
MAX_NS = 9223372036854775807


@dataclass(frozen=True)
class LedgerPoint:
    timestamp: int
    tags: tuple[tuple[str, str], ...]
    value: int


@dataclass(frozen=True)
class ArchivePlan:
    destination: str
    points: frozenset[LedgerPoint]


def _rfc3339(ns: int) -> str:
    seconds, remainder = divmod(ns, 1_000_000_000)
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{remainder:09d}Z"


def _snapshot(client, settings, measurement: str) -> frozenset[LedgerPoint]:
    """Read the exact existing Ledger schema, without truncating nanoseconds.

    Refuse unexpected fields, types or tags rather than silently dropping them.
    Compare full points, not reconstructed LedgerEntry objects or counts.
    """
    query = (
        f'from(bucket: {json.dumps(settings["bucket"])})\n'
        f'  |> range(start: time(v: {MIN_NS}), stop: time(v: {MAX_NS}))\n'
        f'  |> filter(fn: (r) => r._measurement == {json.dumps(measurement)})\n'
        '  |> map(fn: (r) => ({r with _archive_ns: int(v: r._time)}))'
    )
    tables = client.query_api().query(query, org=settings["organization"])
    points = set()
    keys = set()
    for table in tables:
        for record in table.records:
            row = record.values
            if (row.get("_measurement") != measurement
                    or row.get("_field") != "record_count"
                    or type(row.get("_value")) is not int
                    or type(row.get("_archive_ns")) is not int
                    or set(row) - COLUMNS != TAGS
                    or any(not isinstance(row[tag], str) or not row[tag] for tag in TAGS)):
                raise RuntimeError("Unexpected Ledger schema; archive refused without deleting source")
            tags = tuple(sorted((tag, row[tag]) for tag in TAGS))
            timestamp = row["_archive_ns"]
            key = (timestamp, tags)
            if key in keys or not MIN_NS <= timestamp < MAX_NS:
                raise RuntimeError("Duplicate or invalid Ledger point; archive refused")
            keys.add(key)
            points.add(LedgerPoint(timestamp, tags, row["_value"]))
    return frozenset(points)


def _has_points(client, settings, measurement: str) -> bool:
    """Check name occupancy without assuming an existing archive's schema."""
    query = (
        f'from(bucket: {json.dumps(settings["bucket"])})\n'
        f'  |> range(start: time(v: {MIN_NS}), stop: time(v: {MAX_NS}))\n'
        f'  |> filter(fn: (r) => r._measurement == {json.dumps(measurement)})\n'
        '  |> limit(n: 1)'
    )
    return any(table.records for table in
               client.query_api().query(query, org=settings["organization"]))


def prepare_archive(backend, date: str) -> ArchivePlan:
    """Pick an unused destination and capture the exact source."""
    if not re.fullmatch(r"[0-9]{4}_[0-9]{2}_[0-9]{2}", date):
        raise ValueError("Invalid archive date")
    client = backend._new_client()
    try:
        points = _snapshot(client, backend.settings, SOURCE)
        prefix = f"{SOURCE}_archived_{date}"
        for index in range(10000):
            destination = prefix if index == 0 else f"{prefix}_{index}"
            if not _has_points(client, backend.settings, destination):
                return ArchivePlan(destination, points)
        raise RuntimeError("No unused Ledger archive name found")
    finally:
        client.close()


def copy_archive(backend, plan: ArchivePlan) -> None:
    """Write all original tags, integer fields and nanosecond timestamps."""
    from influxdb_client import Point, WritePrecision
    from influxdb_client.client.write_api import SYNCHRONOUS

    client = backend._new_client()
    try:
        if _snapshot(client, backend.settings, SOURCE) != plan.points:
            raise RuntimeError("Ledger changed after review; no archive written")
        if _has_points(client, backend.settings, plan.destination):
            raise RuntimeError("Archive destination is no longer empty")
        records = []
        for original in plan.points:
            point = Point(plan.destination)
            for tag, value in original.tags:
                point.tag(tag, value)
            point.field("record_count", original.value)
            point.time(original.timestamp, WritePrecision.NS)
            records.append(point)
        with client.write_api(write_options=SYNCHRONOUS) as writer:
            for start in range(0, len(records), 500):
                writer.write(bucket=backend.settings["bucket"],
                             org=backend.settings["organization"],
                             record=records[start:start + 500],
                             write_precision=WritePrecision.NS)
        if (_snapshot(client, backend.settings, plan.destination) != plan.points
                or _snapshot(client, backend.settings, SOURCE) != plan.points):
            raise RuntimeError("Archive content verification failed; source has not been deleted")
    finally:
        client.close()


def finish_archive(backend, plan: ArchivePlan) -> None:
    """Delete only the reviewed active Ledger after exact equality checks."""
    if not plan.points or not re.fullmatch(
        SOURCE + r"_archived_[0-9]{4}_[0-9]{2}_[0-9]{2}(?:_[0-9]+)?", plan.destination
    ):
        raise RuntimeError("Invalid archive plan")
    client = backend._new_client()
    try:
        if (_snapshot(client, backend.settings, plan.destination) != plan.points
                or _snapshot(client, backend.settings, SOURCE) != plan.points):
            raise RuntimeError("Ledger or archive changed; source has not been deleted")
        # Narrow deletion to the exact observed time span and reserved source.
        start = min(point.timestamp for point in plan.points)
        stop = max(point.timestamp for point in plan.points) + 1
        client.delete_api().delete(
            start=_rfc3339(start), stop=_rfc3339(stop),
            predicate=f'_measurement="{SOURCE}"',
            bucket=backend.settings["bucket"], org=backend.settings["organization"],
        )
        if (_snapshot(client, backend.settings, SOURCE)
                or _snapshot(client, backend.settings, plan.destination) != plan.points):
            raise RuntimeError("Ledger removal verification failed; retain archive and backup")
    finally:
        client.close()
