"""InfluxDB Flux backend for Entity History Migrator.

The engine intentionally knows nothing about Flux, Influx tags, buckets or the
InfluxDB client. Those details are isolated here so this backend can later be
reimplemented (for example with InfluxQL/line protocol) without changing the
migration engine.
"""

from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import io
import re
from typing import TypedDict

from influxdb_client import Dialect, InfluxDBClient, Point
from influxdb_client.client.write_api import SYNCHRONOUS

from homeassistant.components.influxdb.const import API_VERSION_2, CONF_BUCKET, CONF_ORG
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_VERSION, CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, split_entity_id

from ..const import (
    BACKEND_INFLUXDB_FLUX,
    MIGRATION_TIMEOUT,
    LEDGER_SCHEMA_VERSION,
)

from ..trace import trace_ledger_event
from ..migrator.segment_model import latest_segment_snapshots, snapshot_from_entry
from .base import BackendCapabilities, HistoryBackend, LedgerEntry, PhysicalHistory

CONF_INFLUXDB_ENTRY_ID = "influxdb_entry_id"

_EPOCH = "1970-01-01T00:00:00.000000Z"
_LEDGER_PREFIX = "_ehm_ledger_"
_LEDGER_RANGE = "  |> range(start: time(v: -9223372036854775806), stop: time(v: 9223372036854775807))\n"


class InfluxConnectionSettings(TypedDict):
    """Resolved InfluxDB v2 connection settings."""

    url: str
    organization: str
    bucket: str
    token: str
    verify_ssl: bool


def home_assistant_influxdb_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return enabled Home Assistant InfluxDB v2 entries with connection data."""
    return [
        entry
        for entry in hass.config_entries.async_entries("influxdb", include_disabled=False)
        if entry.data.get(CONF_API_VERSION) == API_VERSION_2
        and all(entry.data.get(key) for key in (CONF_URL, CONF_ORG, CONF_BUCKET, CONF_TOKEN))
    ]


def get_connection_settings(
    hass: HomeAssistant,
    influxdb_entry_id: str | None,
) -> InfluxConnectionSettings | None:
    """Resolve the linked HA InfluxDB entry without switching targets."""
    influx_entry = next(
        (
            candidate
            for candidate in home_assistant_influxdb_entries(hass)
            if candidate.entry_id == influxdb_entry_id
        ),
        None,
    )
    if influx_entry is None:
        return None

    return {
        "url": influx_entry.data[CONF_URL],
        "organization": influx_entry.data[CONF_ORG],
        "bucket": influx_entry.data[CONF_BUCKET],
        "token": influx_entry.data[CONF_TOKEN],
        "verify_ssl": bool(influx_entry.data.get(CONF_VERIFY_SSL, False)),
    }


def validate_connection_data(data: dict) -> None:
    """Validate a raw InfluxDB v2 connection configuration read-only."""
    client = InfluxDBClient(
        url=data[CONF_URL],
        token=data[CONF_TOKEN],
        org=data[CONF_ORG],
        verify_ssl=data.get(CONF_VERIFY_SSL, False),
        timeout=30_000,
    )
    try:
        result = client.buckets_api().find_buckets(
            org=data[CONF_ORG],
            name=data[CONF_BUCKET],
        )
        buckets = result.buckets or []
        if len(buckets) != 1:
            raise LookupError(data[CONF_BUCKET])
    finally:
        client.close()

def _flux_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _utc_nanoseconds(timestamp: str) -> tuple[datetime, int]:
    """Normalize an explicitly zoned RFC3339 timestamp without losing precision."""
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})",
        timestamp,
    )
    if match is None:
        raise ValueError(f"Invalid RFC3339 timestamp: {timestamp!r}")
    whole = datetime.fromisoformat(match[1] + match[3]).astimezone(UTC)
    return whole, int((match[2] or "").ljust(9, "0"))


def _format_nanoseconds(whole: datetime, fraction: int) -> str:
    return f"{whole:%Y-%m-%dT%H:%M:%S}.{fraction:09d}Z"


def _flux_time(timestamp: str) -> str:
    return _format_nanoseconds(*_utc_nanoseconds(timestamp))


def _delete_bounds(start: str, stop: str) -> tuple[str, str]:
    """Translate EHM's [start, stop) to the inclusive InfluxDB 2 DELETE range.

    InfluxDB 2.7.12 passes RFC3339Nano start/stop directly to
    DeleteBucketRangePredicate, whose documented interval is [min, max].
    Keep the final point before stop, but never delete the point at stop.
    """
    begin = _utc_nanoseconds(start)
    end = _utc_nanoseconds(stop)
    if begin >= end:
        raise ValueError("DELETE requires a nonempty half-open interval")
    whole, fraction = end
    if fraction == 0:
        whole -= timedelta(seconds=1)
        fraction = 999_999_999
    else:
        fraction -= 1
    return _format_nanoseconds(*begin), _format_nanoseconds(whole, fraction)


def _count_query(bucket: str, entity_id: str, *, start: str | None, stop: str | None) -> str:
    domain, object_id = split_entity_id(entity_id)
    if start is None:
        if stop is not None:
            raise ValueError("Full-history count cannot specify a stop")
        range_clause = _LEDGER_RANGE
    else:
        stop_clause = "" if stop is None else f", stop: time(v: {_flux_string(stop)})"
        range_clause = f'  |> range(start: time(v: {_flux_string(start)}){stop_clause})\n'
    return (
        f'from(bucket: {_flux_string(bucket)})\n'
        + range_clause
        + f'  |> filter(fn: (r) => '
          f'r.domain == {_flux_string(domain)} and '
          f'r.entity_id == {_flux_string(object_id)})\n'
          f'  |> count(column: "_value")'
    )


def _measurement_count_query(
    bucket: str,
    entity_id: str,
    *,
    start: str,
    stop: str,
) -> str:
    """Count distinct Home Assistant state measurements in one interval.

    Home Assistant writes one state sample as several Flux field records, so
    raw record count cannot be shown as a measurement count. An earlier attempt
    to count unique ``_time`` values across mixed field tables produced wrong
    results. Restrict to primary ``value``/``state`` fields, normalize timestamps
    to one uint schema, then count distinct timestamps server-side.
    """
    domain, object_id = split_entity_id(entity_id)
    return (
        f'from(bucket: {_flux_string(bucket)})\n'
        f'  |> range(start: time(v: {_flux_string(start)}), '
        f'stop: time(v: {_flux_string(stop)}))\n'
        f'  |> filter(fn: (r) => '
        f'r.domain == {_flux_string(domain)} and '
        f'r.entity_id == {_flux_string(object_id)})\n'
        '  |> filter(fn: (r) => r._field == "value" or r._field == "state")\n'
        '  |> map(fn: (r) => ({_value: uint(v: r._time)}))\n'
        '  |> group(columns: [])\n'
        '  |> distinct(column: "_value")\n'
        '  |> count(column: "_value")'
    )


def _history_time_bounds_query(bucket: str, entity_id: str) -> str:
    """Return a Flux query for the first and last sample in full entity history."""
    domain, object_id = split_entity_id(entity_id)
    return (
        f'data = from(bucket: {_flux_string(bucket)})\n'
        f'  |> range(start: time(v: {_flux_string(_EPOCH)}))\n'
        f'  |> filter(fn: (r) => '
        f'r.domain == {_flux_string(domain)} and '
        f'r.entity_id == {_flux_string(object_id)})\n'
        '  |> keep(columns: ["_time"])\n'
        '  |> group(columns: [])\n'
        'first = data |> min(column: "_time") |> set(key: "bound", value: "first")\n'
        'last = data |> max(column: "_time") |> set(key: "bound", value: "last")\n'
        'union(tables: [first, last])\n'
        '  |> keep(columns: ["_time", "bound"])'
    )


def _exact_history_time_bounds_query(bucket: str, entity_id: str) -> str:
    """Use signed nanoseconds rather than the client's truncated datetime."""
    domain, object_id = split_entity_id(entity_id)
    return (
        f'data = from(bucket: {_flux_string(bucket)})\n'
        + _LEDGER_RANGE
        + f'  |> filter(fn: (r) => r.domain == {_flux_string(domain)} and '
          f'r.entity_id == {_flux_string(object_id)})\n'
          '  |> keep(columns: ["_time"])\n'
          '  |> group(columns: [])\n'
          '  |> map(fn: (r) => ({_value: int(v: r._time)}))\n'
          'first = data |> min() |> set(key: "bound", value: "first")\n'
          'last = data |> max() |> set(key: "bound", value: "last")\n'
          'union(tables: [first, last])'
    )


def _physical_history_inventory_query(bucket: str) -> str:
    """One read-only physical-ID inventory, independent of the migration ledger.

    HA stores its domain and entity_id in separate InfluxDB tags. Group
    *after* dropping _value, so mixed field types can share a group. Flux
    count() does not accept a time column; count numeric constants instead.
    """
    return (
        f'base = from(bucket: {_flux_string(bucket)})\n'
        f'  |> range(start: time(v: {_flux_string(_EPOCH)}))\n'
        '  |> filter(fn: (r) => exists r.domain and exists r.entity_id)\n'
        '  |> keep(columns: ["domain", "entity_id", "_time"])\n'
        '  |> group(columns: ["domain", "entity_id"])\n'
        'base |> map(fn: (r) => ({ r with _value: 1 }))\n'
        '  |> count(column: "_value")\n'
        '  |> rename(columns: {_value: "record_count"})\n'
        '  |> yield(name: "count")\n'
        'base |> min(column: "_time") |> yield(name: "first")\n'
        'base |> max(column: "_time") |> yield(name: "last")\n'
    )


def _count_records_and_units(tables) -> tuple[int, set[str]]:
    total = 0
    units: set[str] = set()
    for table in tables:
        for record in table.records:
            value = record.get_value()
            if value is not None:
                total += int(value)
            measurement = record.values.get("_measurement")
            if isinstance(measurement, str) and measurement:
                units.add(measurement)
    return total, units


def _delete_predicate(entity_id: str) -> str:
    domain, object_id = split_entity_id(entity_id)

    def escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    return f'domain="{escape(domain)}" AND entity_id="{escape(object_id)}"'


@dataclass(slots=True)
class InfluxDBFluxBackend(HistoryBackend):
    """InfluxDB v2 history backend implemented with Flux."""

    settings: InfluxConnectionSettings
    ha_instance_id: str | None = None

    @property
    def ledger_measurement(self) -> str:
        """Use the HA instance ID, not a second local UUID or the DB address."""
        if not isinstance(self.ha_instance_id, str) or re.fullmatch(r"[0-9a-f]{32}", self.ha_instance_id) is None:
            raise ValueError("A valid Home Assistant instance ID is required for Ledger operations")
        return _LEDGER_PREFIX + self.ha_instance_id

    backend_type = BACKEND_INFLUXDB_FLUX
    display_name = "InfluxDB v2"
    capabilities = BackendCapabilities(
        supports_copy=True,
        supports_delete=True,
        supports_units=True,
        supports_time_ranges=True,
        supports_ledger=True,
    )

    def connection_details(self) -> tuple[str, ...]:
        """Connection information for the UI, without authentication data."""
        return (
            "Inherited from the Home Assistant InfluxDB integration.",
            f"URL: {self.settings['url']}",
            f"Organization: {self.settings['organization']}",
            f"Bucket: {self.settings['bucket']}",
            f"Verify SSL: {'Yes' if self.settings['verify_ssl'] else 'No'}",
        )

    @property
    def target_name(self) -> str:
        return self.settings["bucket"]

    @property
    def storage_identity(self) -> str:
        """Keep queued deletions tied to this server, organization and bucket."""
        target = json.dumps(
            [self.settings["url"], self.settings["organization"], self.settings["bucket"]]
        )
        return hashlib.sha256(target.encode("utf-8")).hexdigest()

    @property
    def write_enabled(self) -> bool:
        return True

    def _new_client(self) -> InfluxDBClient:
        return InfluxDBClient(
            url=self.settings["url"],
            token=self.settings["token"],
            org=self.settings["organization"],
            verify_ssl=self.settings["verify_ssl"],
            timeout=MIGRATION_TIMEOUT * 1000,
        )

    def verify_connection(self) -> None:
        client = self._new_client()
        try:
            result = client.buckets_api().find_buckets(
                org=self.settings["organization"],
                name=self.settings["bucket"],
            )
            buckets = result.buckets or []
            if len(buckets) != 1:
                raise ConnectionError(
                    f"InfluxDB bucket {self.settings['bucket']!r} was not found uniquely"
                )
        finally:
            client.close()

    def count_records_and_units(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> tuple[int, set[str]]:
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _count_query(
                    self.settings["bucket"],
                    entity_id,
                    start=_flux_time(start),
                    stop=_flux_time(stop),
                ),
                org=self.settings["organization"],
            )
            return _count_records_and_units(tables)
        finally:
            client.close()

    def count_all_records(self, entity_id: str) -> int:
        """Count one exact physical alias across the entire supported time range."""
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _count_query(self.settings["bucket"], entity_id, start=None, stop=None),
                org=self.settings["organization"],
            )
            records, _ = _count_records_and_units(tables)
            return records
        finally:
            client.close()

    def count_measurements(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> int:
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _measurement_count_query(
                    self.settings["bucket"],
                    entity_id,
                    start=_flux_time(start),
                    stop=_flux_time(stop),
                ),
                org=self.settings["organization"],
            )
            total = 0
            for table in tables:
                for record in table.records:
                    value = record.get_value()
                    if value is not None:
                        total += int(value)
            return total
        finally:
            client.close()

    def count_all_history(self, entity_id: str) -> int:
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _count_query(
                    self.settings["bucket"],
                    entity_id,
                    start=_EPOCH,
                    stop=None,
                ),
                org=self.settings["organization"],
            )
            total, _ = _count_records_and_units(tables)
            return total
        finally:
            client.close()

    def history_time_bounds(
        self, entity_id: str
    ) -> tuple[str | None, str | None]:
        """Return full-history first/last sample timestamps in UTC."""
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _history_time_bounds_query(self.settings["bucket"], entity_id),
                org=self.settings["organization"],
            )
            first: str | None = None
            last: str | None = None
            for table in tables:
                for record in table.records:
                    bound = record.values.get("bound")
                    timestamp = record.get_time()
                    if timestamp is None:
                        continue
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=UTC)
                    value = timestamp.astimezone(UTC).isoformat(timespec="seconds")
                    if bound == "first":
                        first = value
                    elif bound == "last":
                        last = value
            return first, last
        finally:
            client.close()

    def history_time_bounds_exact(self, entity_id: str) -> tuple[str | None, str | None]:
        """Read exact bounds over the backend's full supported time range."""
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _exact_history_time_bounds_query(self.settings["bucket"], entity_id),
                org=self.settings["organization"],
            )
            bounds: dict[str, str] = {}
            for table in tables:
                for record in table.records:
                    bound = record.values.get("bound")
                    value = record.get_value()
                    if bound not in {"first", "last"} or type(value) is not int or bound in bounds:
                        raise ValueError("Invalid exact history bounds result")
                    seconds, fraction = divmod(value, 1_000_000_000)
                    bounds[bound] = _format_nanoseconds(
                        datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds), fraction,
                    )
            if bounds and set(bounds) != {"first", "last"}:
                raise ValueError("Incomplete exact history bounds result")
            return bounds.get("first"), bounds.get("last")
        finally:
            client.close()

    def list_physical_history(self) -> dict[str, PhysicalHistory]:
        """Inventory stored domain.entity_id pairs for a backend-agnostic caller."""
        client = self._new_client()
        try:
            tables = client.query_api().query(
                _physical_history_inventory_query(self.settings["bucket"]),
                org=self.settings["organization"],
            )
            results: dict[str, PhysicalHistory] = {}
            for table in tables:
                for row in table.records:
                    domain = row.values.get("domain")
                    object_id = row.values.get("entity_id")
                    if not isinstance(domain, str) or not isinstance(object_id, str):
                        continue
                    if not domain or not object_id:
                        continue
                    entity_id = f"{domain}.{object_id}"
                    item = results.setdefault(
                        entity_id,
                        {
                            "entity_id": entity_id,
                            "record_count": 0,
                            "first_seen": None,
                            "last_seen": None,
                        },
                    )
                    result = row.values.get("result")
                    if result == "count":
                        item["record_count"] = int(row.values.get("record_count") or 0)
                    elif result in {"first", "last"}:
                        timestamp = row.get_time()
                        if timestamp is None:
                            raise RuntimeError(
                                f"InfluxDB returned a {result} bound without _time "
                                f"for {entity_id}"
                            )
                        if timestamp.tzinfo is None:
                            timestamp = timestamp.replace(tzinfo=UTC)
                        iso_time = timestamp.astimezone(UTC).isoformat()
                        item["first_seen" if result == "first" else "last_seen"] = iso_time
            # Never treat an incomplete backend result as a complete scan.
            for item in results.values():
                if (
                    not item["record_count"]
                    or item["first_seen"] is None
                    or item["last_seen"] is None
                ):
                    raise RuntimeError(
                        f"InfluxDB inventory is incomplete for {item['entity_id']}"
                    )
            return results
        finally:
            client.close()

    def _resolve_bucket_ids(self, client: InfluxDBClient) -> tuple[str, str]:
        """Resolve IDs required by the tested Flux ``to()`` write path.

        Using bucket/org names with ``to()`` failed in testing with
        ``could not find org``. Resolving and writing with bucketID/orgID is
        therefore deliberate, not cosmetic.
        """
        result = client.buckets_api().find_buckets(
            org=self.settings["organization"],
            name=self.settings["bucket"],
        )
        buckets = result.buckets or []
        if len(buckets) != 1 or not buckets[0].id or not buckets[0].org_id:
            raise RuntimeError(
                "Could not resolve exactly one InfluxDB bucket/org ID pair for "
                f"{self.settings['bucket']!r}"
            )
        return buckets[0].id, buckets[0].org_id

    def diagnostic_history_snapshot(self, entity_id: str) -> Counter:
        """Read exact field-record multiset for one generated E2E alias.

        Normalize only its physical entity_id, retain domain and every other
        tag, field type/value, measurement and exact nanosecond timestamp.
        This read-only helper is used by the live E2E diagnostics, not Worker.
        """
        domain, object_id = split_entity_id(entity_id)
        query = (
            f'from(bucket: {_flux_string(self.settings["bucket"])})\n'
            + _LEDGER_RANGE
            + f'  |> filter(fn: (r) => r.domain == {_flux_string(domain)} and '
            f'r.entity_id == {_flux_string(object_id)})\n'
            '  |> map(fn: (r) => ({r with _ehm_diagnostic_ns: int(v: r._time)}))'
        )
        reserved = {"result", "table", "_start", "_stop", "_time", "_measurement",
                    "_field", "_value", "_ehm_diagnostic_ns", "entity_id"}
        snapshot = Counter()
        client = self._new_client()
        try:
            for record in client.query_api().query_stream(query, org=self.settings["organization"]):
                values = record.values
                tags = tuple(sorted((key, value) for key, value in values.items()
                                    if key not in reserved and value is not None))
                value = values["_value"]
                snapshot[(values["_measurement"], int(values["_ehm_diagnostic_ns"]), tags,
                          values["_field"], type(value).__name__, value)] += 1
        finally:
            client.close()
        return snapshot

    def copy_records(
        self,
        source_entity_id: str,
        target_entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> None:
        source_domain, source_object_id = split_entity_id(source_entity_id)
        target_domain, target_object_id = split_entity_id(target_entity_id)

        client = self._new_client()
        try:
            bucket_id, org_id = self._resolve_bucket_ids(client)
            query = (
                f'from(bucket: {_flux_string(self.settings["bucket"])})\n'
                f'  |> range(start: time(v: {_flux_string(_flux_time(start))}), '
                f'stop: time(v: {_flux_string(_flux_time(stop))}))\n'
                f'  |> filter(fn: (r) => '
                f'r.domain == {_flux_string(source_domain)} and '
                f'r.entity_id == {_flux_string(source_object_id)})\n'
                f'  |> set(key: "domain", value: {_flux_string(target_domain)})\n'
                f'  |> set(key: "entity_id", value: {_flux_string(target_object_id)})\n'
                f'  |> to(bucketID: {_flux_string(bucket_id)}, '
                f'orgID: {_flux_string(org_id)})'
                # Flux to() infers all original string tag columns by default.
                # Restricting tagColumns to domain/entity_id loses other tags.
            )
            client.query_api().query(query, org=self.settings["organization"])
        finally:
            client.close()

    def delete_records(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> None:
        inclusive_start, inclusive_stop = _delete_bounds(start, stop)
        client = self._new_client()
        try:
            client.delete_api().delete(
                start=inclusive_start,
                stop=inclusive_stop,
                predicate=_delete_predicate(entity_id),
                bucket=self.settings["bucket"],
                org=self.settings["organization"],
            )
        finally:
            client.close()
    def has_ledger_records(self) -> bool:
        """Detect audit rows (excluding initialization) in this instance Ledger."""
        client = self._new_client()
        try:
            query = (
                f'from(bucket: {_flux_string(self.settings["bucket"])})\n'
                + _LEDGER_RANGE
                + f'  |> filter(fn: (r) => r._measurement == {_flux_string(self.ledger_measurement)} and r._field != "initialized")\n'
                + '  |> limit(n: 1)'
            )
            return any(table.records for table in client.query_api().query(
                query, org=self.settings["organization"],
            ))
        finally:
            client.close()

    def _ledger_query(self) -> str:
        return (
            f'from(bucket: {_flux_string(self.settings["bucket"])})\n'
            + _LEDGER_RANGE
            + f'  |> filter(fn: (r) => r._measurement == {_flux_string(self.ledger_measurement)})\n'
        )

    def ledger_schema_version(self) -> int | None:
        """Inspect the marker only; recognize the old marker for reset, not loading."""
        client = self._new_client()
        try:
            markers = [
                record for table in client.query_api().query(
                    self._ledger_query() + '  |> filter(fn: (r) => r._field == "initialized")',
                    org=self.settings["organization"],
                ) for record in table.records
            ]
        finally:
            client.close()
        if not markers:
            if self.has_ledger_records():
                raise ValueError("Ledger audit rows exist without initialization marker")
            return None
        if len(markers) != 1 or type(version := markers[0].get_value()) is not int or version < 1:
            raise ValueError("Invalid instance Ledger initialization marker")
        values = markers[0].values
        if values.get("record_type") != "initialization" and not (
            version == 1 and values.get("kind") == "initialized"
        ):
            raise ValueError("Invalid instance Ledger initialization marker")
        return version

    def _ledger_initialized(self) -> bool:
        version = self.ledger_schema_version()
        if version is None:
            return False
        if version != LEDGER_SCHEMA_VERSION:
            raise ValueError("Incompatible instance Ledger schema")
        return True

    @staticmethod
    def _ledger_csv_records(text: str) -> Counter:
        """Compare annotated records independently of Flux table order/numbering."""
        types = groups = defaults = columns = None
        records = Counter()
        for row in csv.reader(io.StringIO(text)):
            if not row:
                continue
            if row[0] == "#datatype":
                types, groups, defaults, columns = row, None, None, None
            elif row[0] == "#group":
                groups = row
            elif row[0] == "#default":
                defaults = row
            elif row[0] != "":
                raise ValueError("Unexpected Ledger CSV annotation")
            elif columns is None:
                columns = row
                if (not {"_measurement", "_field", "_time", "_value"} <= set(columns)
                        or not all(item is not None and len(item) == len(columns)
                                   for item in (types, groups, defaults))):
                    raise ValueError("Invalid Ledger CSV schema")
            else:
                if len(row) != len(columns):
                    raise ValueError("Invalid Ledger CSV record")
                record = tuple(sorted(
                    (name, types[index], groups[index], value or defaults[index])
                    for index, (name, value) in enumerate(zip(columns, row))
                    if name not in {"", "result", "table", "_start", "_stop"}
                ))
                records[record] += 1
        return records

    def ledger_export_matches(self, expected_export: str) -> bool:
        return self._ledger_csv_records(self.export_ledger()) == self._ledger_csv_records(expected_export)

    def export_ledger(self) -> str:
        """Annotated CSV preserves field types, tags and nanosecond timestamps."""
        client = self._new_client()
        try:
            rows = client.query_api().query_csv(
                self._ledger_query(), org=self.settings["organization"],
                dialect=Dialect(header=True, delimiter=",",
                                annotations=["datatype", "group", "default"],
                                date_time_format="RFC3339Nano"),
            )
            output = io.StringIO(newline="")
            csv.writer(output).writerows(rows)
            result = output.getvalue()
            records = self._ledger_csv_records(result)
            if not records and self.ledger_schema_version() is not None:
                raise ValueError("Ledger export unexpectedly contains no records")
            return result
        finally:
            client.close()

    def assert_ledger_reset_safe(self) -> None:
        """Check intent/completion pairs even for the previous marker format."""
        client = self._new_client()
        try:
            records = [
                row.values for table in client.query_api().query(
                    self._ledger_query(), org=self.settings["organization"],
                ) for row in table.records
            ]
        finally:
            client.close()
        starts, completions, required, seen = set(), set(), set(), set()
        deletion_operations = {}
        for row in records:
            current = row.get("record_type") == "marker"
            marker = row.get("marker") if current else row.get("kind")
            if not isinstance(marker, str):
                if current:
                    raise ValueError("Invalid Ledger marker; reset is blocked")
                continue
            if marker in {"migration_started", "migration_complete"}:
                action, state = "migration", marker.removeprefix("migration_")
            elif marker in {"deleted_keep_pending", "deleted_delete_pending",
                            "deleted_keep_complete", "deleted_delete_complete"}:
                action, state = marker.rsplit("_", 1)
            elif current and marker.startswith((
                "copy_count_verified:", "source_delete_intent:",
                "archive_copy_count_verified:", "target_delete_intent:", "target_cleared:",
                "deletion_intent:",
            )):
                action = "deleted_delete" if marker.startswith("deletion_intent:") else "migration"
                state = "step"
            else:
                if current and marker != "deleted":
                    raise ValueError("Unknown Ledger marker; reset is blocked")
                continue
            if current:
                key = (action, row.get("registry_entry_id"),
                       row.get("timeline_event_id"), row.get("operation_id"))
            else:
                # Limited old-schema evidence inspection only, not a loader.
                key = ("legacy", action, row.get(
                    "operation_id" if action == "migration" else "timeline_event_id"))
            if not all(isinstance(item, str) and item for item in key):
                raise ValueError("Invalid Ledger operation identity; reset is blocked")
            if current and action.startswith("deleted_"):
                deletion = key[1:3]
                operation = (action, key[3])
                if deletion_operations.setdefault(deletion, operation) != operation:
                    raise ValueError("Conflicting deletion operations; reset is blocked")
            identity = (key, marker)
            if identity in seen:
                raise ValueError("Duplicate Ledger operation evidence; reset is blocked")
            seen.add(identity)
            if state == "step":
                required.add(key)
            elif state in {"started", "pending"}:
                starts.add(key)
            else:
                completions.add(key)
        if starts != completions or not required <= starts:
            raise ValueError("Ledger contains an unresolved operation; reset is blocked")

    def reset_ledger(self, expected_export: str) -> None:
        """Delete the exact instance measurement only, never entity history."""
        if not self.write_enabled:
            raise PermissionError("Backend writes are disabled")
        self.assert_ledger_reset_safe()
        if not self.ledger_export_matches(expected_export):
            raise ValueError("Ledger changed after backup; reset is blocked")
        client = self._new_client()
        try:
            client.delete_api().delete(
                start="1677-09-21T00:12:43.145224194Z",
                stop="2262-04-11T23:47:16.854775806Z",
                predicate=f'_measurement="{self.ledger_measurement}"',
                bucket=self.settings["bucket"], org=self.settings["organization"],
            )
        finally:
            client.close()
        if self.ledger_schema_version() is not None or self.has_ledger_records():
            raise RuntimeError("Ledger reset could not be verified")

    def initialize_ledger(self, fresh: bool) -> bool:
        """Initialize only empty local metadata; do not repair mismatches."""
        initialized = self._ledger_initialized()
        if fresh and self.has_ledger_records():
            raise ValueError("Incomplete EHM clean start: instance Ledger contains audit rows")
        if initialized:
            return False
        if not fresh:
            raise ValueError("Instance Ledger marker missing; restore matching EHM metadata")
        point = (
            Point(self.ledger_measurement)
            .tag("record_type", "initialization")
            .field("initialized", LEDGER_SCHEMA_VERSION)
            .time(datetime.now(UTC))
        )
        client = self._new_client()
        try:
            client.write_api(write_options=SYNCHRONOUS).write(
                bucket=self.settings["bucket"], org=self.settings["organization"], record=point,
            )
        finally:
            client.close()
        if not self._ledger_initialized():
            raise RuntimeError("Instance Ledger initialization could not be verified")
        return True

    def list_ledger_entries(self, registry_entry_id: str) -> list[LedgerEntry]:
        """Read migration Ledger records for one stable Registry identity."""
        rows = self._list_ledger_entries("registry_entry_id", registry_entry_id)
        ids = {row["segment_id"] for row in rows if row["record_type"] == "segment"}
        all_rows = {row["record_id"]: row for row in rows}
        revisions = self.list_ledger_entries_by_segments(ids)
        if {row["segment_id"] for row in revisions} != ids:
            raise ValueError("Missing complete Ledger segment history")
        for row in revisions:
            previous = all_rows.get(row["record_id"])
            if previous is not None and previous != row:
                raise ValueError("Conflicting Ledger rows")
            all_rows[row["record_id"]] = row
        return list(all_rows.values())

    def list_ledger_entries_by_physical(self, entity_id: str) -> list[LedgerEntry]:
        """Read matching physical-alias audit rows across Registry identities."""
        return self._list_ledger_entries("physical_entity_id", entity_id)

    def list_ledger_entries_by_logical(self, entity_id: str) -> list[LedgerEntry]:
        return self._list_ledger_entries("logical_entity_id", entity_id)

    def list_ledger_entries_by_segment(self, segment_id: str) -> list[LedgerEntry]:
        return self._list_ledger_entries("segment_id", segment_id)

    def list_ledger_entries_by_segments(self, segment_ids: set[str]) -> list[LedgerEntry]:
        """Batch exact tag predicates, keeping every revision across owners and aliases."""
        ids = sorted(segment_ids)
        return [row for offset in range(0, len(ids), 50)
                for row in self._list_ledger_entries("segment_id", ids[offset:offset + 50])]

    def list_ledger_entries_by_operation(self, operation_id: str) -> list[LedgerEntry]:
        return self._list_ledger_entries("operation_id", operation_id)

    def _list_ledger_entries(self, tag: str, value: str | list[str]) -> list[LedgerEntry]:
        if tag not in {"registry_entry_id", "physical_entity_id", "logical_entity_id", "segment_id", "operation_id"}:
            raise ValueError("Unsupported Ledger lookup tag")
        values = [value] if isinstance(value, str) else value
        if not values:
            return []
        predicate = " or ".join(f"r.{tag} == {_flux_string(item)}" for item in values)
        client = self._new_client()
        try:
            query = (
                f'from(bucket: {_flux_string(self.settings["bucket"])})\n'
                + _LEDGER_RANGE
                + f'  |> filter(fn: (r) => '
                f'r._measurement == {_flux_string(self.ledger_measurement)} and '
                f'exists r.{tag} and ({predicate}) and '
                'r._field == "record_count")\n'
                '  |> sort(columns: ["_time"])'
            )
            tables = client.query_api().query(
                query, org=self.settings["organization"]
            )
            result: list[LedgerEntry] = []
            seen: set[str] = set()
            for table in tables:
                for record in table.records:
                    values = record.values
                    record_id = str(values.get("record_id", ""))
                    if not record_id or record_id in seen:
                        raise ValueError("Missing or duplicate Ledger row identity")
                    seen.add(record_id)
                    if values.get("record_type") not in {"segment", "marker"}:
                        raise ValueError("Incompatible Ledger row schema")
                    result.append(
                        {
                            "record_id": record_id,
                            "registry_entry_id": str(values.get("registry_entry_id", "")),
                            "timeline_event_id": str(values.get("timeline_event_id", "")),
                            "operation_id": str(values.get("operation_id", "")),
                            "record_type": str(values["record_type"]),
                            "marker": str(values.get("marker", "")),
                            "segment_id": str(values.get("segment_id", "")),
                            "segment_revision": int(values.get("segment_revision", 0)),
                            "segment_state": str(values.get("segment_state", "")),
                            "logical_entity_id": str(values.get("logical_entity_id", "")),
                            "physical_entity_id": str(values.get("physical_entity_id", "")),
                            "start": str(values.get("segment_start", "")),
                            "stop": str(values.get("segment_stop", "")),
                            "record_count": int(record.get_value() or 0),
                            "created_at": str(values.get("created_at", "")),
                        }
                    )
            result.sort(key=lambda item: item["created_at"])
            return result
        finally:
            client.close()

    def append_ledger_entry(self, entry: LedgerEntry) -> None:
        """Append one metadata point; retries with the same record ID are safe."""
        try:
            existing = (self.list_ledger_entries_by_segment(entry["segment_id"])
                        if entry["record_type"] == "segment" else
                        self.list_ledger_entries_by_operation(entry["operation_id"]))
            for item in existing:
                if item["record_id"] == entry["record_id"]:
                    if any(item[key] != entry[key] for key in entry if key != "created_at"):
                        raise ValueError("Conflicting Ledger retry")
                    trace_ledger_event("LEDGER SKIP", entry)
                    return
            if entry["record_type"] == "segment":
                latest_segment_snapshots(snapshot_from_entry(row) for row in [*existing, entry])

            point = (
                Point(self.ledger_measurement)
                .tag("registry_entry_id", entry["registry_entry_id"])
                .tag("record_id", entry["record_id"])
                .tag("record_type", entry["record_type"])
                .tag("timeline_event_id", entry["timeline_event_id"])
                .tag("operation_id", entry["operation_id"])
                .tag("logical_entity_id", entry["logical_entity_id"])
                .tag("physical_entity_id", entry["physical_entity_id"])
                .tag("segment_start", entry["start"])
                .tag("segment_stop", entry["stop"])
                .tag("created_at", entry["created_at"])
                .field("record_count", int(entry["record_count"]))
                .time(datetime.fromisoformat(entry["created_at"]))
            )

            if entry["record_type"] == "segment":
                point.tag("segment_id", entry["segment_id"])
                point.tag("segment_revision", str(entry["segment_revision"]))
                point.tag("segment_state", entry["segment_state"])
            else:
                point.tag("marker", entry["marker"])

            client = self._new_client()
            try:
                client.write_api(write_options=SYNCHRONOUS).write(
                    bucket=self.settings["bucket"],
                    org=self.settings["organization"],
                    record=point,
                )
            finally:
                client.close()
        except Exception as err:
            trace_ledger_event("LEDGER ERROR", entry, error=type(err).__name__)
            raise
        else:
            trace_ledger_event("LEDGER APPEND", entry)
