"""Explicit end-to-end diagnostics against the linked live HA/InfluxDB.

Only newly allocated, preflighted Counter identities are used. Successful
cleanup goes through the normal deletion approval and Worker, not raw DELETE.
On failure/cancellation retain the fixture and trace for diagnosis.
"""

from __future__ import annotations

import asyncio
from collections import Counter as Multiset
from dataclasses import dataclass, field
from datetime import datetime
from time import monotonic
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.counter.const import DATA_COMPONENT
from homeassistant.components.counter.entity import Counter
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .backends.influxdb_flux import CONF_INFLUXDB_ENTRY_ID, InfluxDBFluxBackend
from .const import (
    CONF_BACKEND_CONFIG, DOMAIN, E2E_POLL_INTERVAL, E2E_RAPID_SETTLING_DELAY,
    E2E_SETTLING_DELAY, MIGRATION_TIMEOUT,
)
from .helpers import async_history_operation, async_run_write
from .migrator.ledger import (
    assert_exclusive_scope, deletion_decision_state, latest_segment_states,
    prepare_deletion_history,
)

E2E_SERVICE = "run_e2e"
# Selectable groups contain the existing independently verified scenarios.
E2E_GROUPS = {
    "migrator.rename": (
        "migration_rename",
        "migration_repeated_rename",
        "migration_rename_back",
        "migration_rapid_rename",
    ),
    "migrator.delete": ("migration_delete", "migration_keep"),
    "migrator.restore": ("migration_restore", "migration_restore_rename"),
    "orphanic.scan": ("orphanic_scan", "orphanic_invalidation"),
    "orphanic.ignore": ("orphanic_ignore",),
    "orphanic.clear": ("orphanic_clear", "orphanic_clear_selected"),
    "orphanic.restore": ("orphanic_restore",),
}
E2E_TEST_NAMES = tuple(name for group in E2E_GROUPS.values() for name in group)


def _confirm_writes(value):
    if value is not True:
        raise vol.Invalid("Explicit boolean true is required")
    return value


E2E_SCHEMA = vol.Schema({
    vol.Required("test"): vol.In(("all", *E2E_GROUPS)),
    vol.Required("confirm_test_writes"): _confirm_writes,
})


class E2EFailure(RuntimeError):
    """The live result differs from the expected invariant."""


class E2ESkip(RuntimeError):
    """The live environment does not meet the prerequisites."""


def require(condition, message):
    if not condition:
        raise E2EFailure(message)


def timestamp_ns(value: str) -> int:
    """Convert EHM's microsecond UTC lifecycle bounds without float rounding."""
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Lifecycle timestamp must be timezone aware")
    epoch = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
    delta = stamp - epoch
    return ((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1000


def same_history_prefix(expected, actual):
    """No changed, lost or additional records within the captured time prefix."""
    if not expected:
        return True
    cutoff = max(row[1] for row in expected)
    return expected == Multiset({row: count for row, count in actual.items()
                                 if row[1] <= cutoff})


def point_fields(point):
    """Expected field records from the linked HA writer, without hard-coded attributes."""
    timestamp = timestamp_ns(point["time"].isoformat())
    return Multiset(
        (point["measurement"], timestamp, name, type(value).__name__, value)
        for name, value in point["fields"].items()
    )


def recorded_fields(snapshot):
    """Project exact snapshots for the ingestion barrier; retain tags in integrity checks."""
    records = Multiset()
    for (measurement, timestamp, _tags, field_name, field_type, value), count in snapshot.items():
        records[(measurement, timestamp, field_name, field_type, value)] += count
    return records


def snapshot_covers(snapshot, plan):
    """Every field record must belong to exactly one approved half-open scope."""
    for row in snapshot:
        count = sum(timestamp_ns(item["start"]) <= row[1] < timestamp_ns(item["stop"])
                    for item in plan)
        if count != 1:
            return False
    return sum(snapshot.values()) == sum(item["record_count"] for item in plan)


@dataclass
class Fixture:
    unique_id: str
    aliases: tuple[str, ...]
    current: str
    owner: str | None = None
    entity: Counter | None = None
    deleted_event: dict | None = None
    expected: Multiset = field(default_factory=Multiset)


class LiveSuite:
    def __init__(self, hass, entry, trace, run_id):
        self.hass = hass
        self.entry = entry
        self.trace = trace
        self.run_id = run_id
        self.loaded = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        if not self.loaded:
            raise E2ESkip("EHM is not loaded")
        self.backend = self.loaded["backend"]
        self.timeline = self.loaded["timeline"]
        self.journal = self.loaded["journal"]
        self.manager = self.loaded.get("orphanic")
        self.component = hass.data.get(DATA_COMPONENT)
        self.registry = er.async_get(hass)
        self.storage_identity = self.backend.storage_identity
        self.fixtures = []
        self.settling_delay = E2E_SETTLING_DELAY
        self.pending_records = {}
        self.recording_error = None
        self.influx_entry = None
        self.influx_runtime = None
        self.aliases = set()
        self.timeout = max(120, int(self.loaded["migration_delay"]) + 2 * MIGRATION_TIMEOUT + 60)

    def check(self):
        require(self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id) is self.loaded,
                "Integration reloaded")
        require(self.backend.storage_identity == self.storage_identity, "Database target changed")
        require(self.journal.healthy and self.timeline.monitoring_healthy,
                "Journal or monitoring is unhealthy")
        if self.influx_entry is not None:
            require(getattr(self.influx_entry, "runtime_data", None) is self.influx_runtime,
                    "Linked InfluxDB integration reloaded")
        require(self.recording_error is None, self.recording_error or "")

    def preflight(self):
        if not isinstance(self.backend, InfluxDBFluxBackend):
            raise E2ESkip("E2E currently requires InfluxDB v2")
        if not self.backend.write_enabled or not self.backend.capabilities.supports_delete:
            raise E2ESkip("Backend writes/deletion are disabled")
        if self.component is None:
            raise E2ESkip("Counter integration must already be loaded")
        if self.manager is None:
            raise E2ESkip("Orphanic is not loaded")
        if self.manager.blocked_reason or self.manager.scan_status == "scanning":
            raise E2ESkip("Migrator or Orphanic is busy or blocked")
        self.check()
        connection = self.entry.data.get(CONF_BACKEND_CONFIG, {})
        influx_entry = self.hass.config_entries.async_get_entry(connection.get(CONF_INFLUXDB_ENTRY_ID))
        runtime = getattr(influx_entry, "runtime_data", None)
        if not callable(getattr(runtime, "event_to_json", None)):
            raise E2ESkip("Linked HA InfluxDB event converter is unavailable")
        self.influx_entry, self.influx_runtime = influx_entry, runtime

    @callback
    def capture_recording(self, event):
        """Observe only allocated native Counter events; never write to InfluxDB."""
        alias = event.data.get("entity_id")
        if alias not in self.aliases or event.data.get("new_state") is None:
            return
        try:
            point = self.influx_runtime.event_to_json(event)
            if point is None or not point.get("fields"):
                raise E2EFailure("Allocated Counter state excluded by the linked writer")
            self.pending_records.setdefault(alias, Multiset()).update(point_fields(point))
        except Exception as err:  # noqa: BLE001 - fail the scenario, not the HA event bus
            self.recording_error = f"Cannot establish expected recording: {type(err).__name__}"

    async def recorded_snapshot(self, alias, *, values=(), required=False):
        """Wait for every captured field, not just numeric values or a quiet period."""
        started = monotonic()
        deadline = started + 120
        while True:
            snapshot = await self.snapshot(alias)
            pending = self.pending_records.get(alias, Multiset())
            seen = {row[5] for row in snapshot if row[3] == "value"}
            expected_values = {row[4] for row in pending if row[2] == "value"}
            if ((pending or not required) and set(values) <= expected_values
                    and set(values) <= seen and pending <= recorded_fields(snapshot)):
                self.pending_records.pop(alias, None)
                if pending:
                    await self.log(f"RECORDING VERIFIED entity={alias} fields={sum(pending.values())} "
                                   f"wait={monotonic() - started:.3f}s")
                return snapshot
            if monotonic() >= deadline:
                missing = sum((pending - recorded_fields(snapshot)).values())
                raise E2EFailure(f"Recording incomplete: {missing} missing fields; check InfluxDB filters/batching/precision")
            await asyncio.sleep(E2E_POLL_INTERVAL)

    async def log(self, message):
        await self.trace.async_write(f"E2E run={self.run_id} {message}")

    async def wait(self, label, predicate, *, timeout=None):
        deadline = monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            self.check()
            value = predicate()
            if value:
                return value
            if monotonic() >= deadline:
                raise E2EFailure(f"Timeout: {label}")
            await asyncio.sleep(E2E_POLL_INTERVAL)

    async def read(self, fn, *args):
        self.check()
        value = await self.hass.async_add_executor_job(fn, *args)
        self.check()
        return value

    async def snapshot(self, alias):
        require(alias in self.aliases, "Snapshot outside test allocation")
        return await self.read(self.backend.diagnostic_history_snapshot, alias)

    def assert_absent(self, alias):
        require(alias in self.aliases, "Alias outside test allocation")
        require(self.registry.async_get(alias) is None and self.hass.states.get(alias) is None,
                f"Alias is occupied: {alias}")

    def assert_owner(self, fixture):
        row = self.registry.async_get(fixture.current)
        require(row is not None and row.id == fixture.owner
                and row.unique_id == fixture.unique_id and row.platform == "counter",
                f"Test identity no longer owns {fixture.current}")

    async def settle_registry(self):
        await self.wait("Registry event processing", lambda: self.manager.blocked_reason
                        != "Migrator is processing Entity Registry changes", timeout=120)

    async def idle(self):
        await self.wait("Migrator idle", lambda: not self.manager.blocked_reason
                        and self.manager.scan_status != "scanning", timeout=self.timeout)

    async def allocate(self):
        unique = "ehm_test_" + uuid4().hex
        aliases = tuple(f"counter.{unique}_{suffix}" for suffix in ("a", "b", "c"))
        fixture = Fixture(unique, aliases, aliases[0])
        for alias in aliases:
            require(alias not in self.aliases and alias not in self.manager.ignored_ids, "Generated alias already allocated or ignored")
            require(self.registry.async_get(alias) is None and self.hass.states.get(alias) is None,
                    f"Generated alias is occupied: {alias}")
            require(not await self.read(self.backend.diagnostic_history_snapshot, alias),
                    f"Generated alias has database history: {alias}")
            require(not await self.read(self.backend.list_ledger_entries_by_physical, alias)
                    and not await self.read(self.backend.list_ledger_entries_by_logical, alias),
                    f"Generated alias has Ledger evidence: {alias}")
        require(not any(event.get("entity_id") in aliases or event.get("previous_entity_id") in aliases
                        for event in self.timeline.entries()), "Generated alias has Timeline evidence")
        require(self.registry.async_get_entity_id("counter", "counter", unique) is None
                and ("counter", "counter", unique) not in self.registry.deleted_entities,
                "Generated unique ID already exists")
        self.aliases.update(aliases)
        self.fixtures.append(fixture)
        await self.log(f"ALLOCATE aliases={','.join(aliases)} unique_id={unique}")
        return fixture

    async def create(self, fixture, *, restore=False):
        self.check()
        self.assert_absent(fixture.current)
        old_owner = fixture.owner
        if restore:
            deleted = self.registry.deleted_entities.get(("counter", "counter", fixture.unique_id))
            require(deleted is not None and deleted.id == old_owner
                    and deleted.entity_id == fixture.current, "Deleted identity cannot be restored")
        entity = Counter.from_storage({
            "id": fixture.unique_id, "name": fixture.current.split(".", 1)[1],
            "initial": 0, "step": 1, "restore": False, "minimum": None, "maximum": None,
        })
        entity.entity_id = fixture.current
        fixture.entity = entity
        await self.component.async_add_entities([entity])
        row = self.registry.async_get(fixture.current)
        require(row is not None and row.unique_id == fixture.unique_id and row.platform == "counter"
                and entity.entity_id == fixture.current, "Counter creation did not use the allocated identity")
        fixture.owner = row.id
        if restore:
            require(row.id == old_owner, "Restore allocated a different Registry Entry ID")
        # Only a successfully allocated native fixture receives the shorter settling delay.
        require(self.journal.diagnostic_delays is not None, "E2E timing scope is not active")
        self.journal.diagnostic_delays[row.id] = self.settling_delay
        await self.wait("Counter state", lambda: self.hass.states.get(fixture.current) is not None)
        event_type = "restore" if restore else "create"
        await self.wait(event_type, lambda: (event := self.timeline.latest_event(fixture.owner))
                        and event["event_type"] == event_type and event["entity_id"] == fixture.current)
        await self.settle_registry()
        fixture.deleted_event = None
        await self.log(f"{event_type.upper()} entity={fixture.current} registry={fixture.owner}")

    async def generate(self, fixture, base):
        self.assert_owner(fixture)
        values = set(range(base + 1, base + 6))
        for value in sorted(values):
            self.check()
            self.assert_owner(fixture)
            await self.hass.services.async_call("counter", "set_value",
                {"entity_id": fixture.current, "value": value}, blocking=True)
            require(self.hass.states.get(fixture.current).state == str(value), "Counter state did not update")
            await asyncio.sleep(0.1)
        snapshot = await self.recorded_snapshot(fixture.current, values=values, required=True)
        require(same_history_prefix(fixture.expected, snapshot), "Earlier history changed while generating data")
        fixture.expected = snapshot
        await self.log(f"DATA entity={fixture.current} generated={len(values)} records={sum(snapshot.values())}")

    async def rename(self, fixture, target, *, wait=True):
        self.check()
        self.assert_owner(fixture)
        self.assert_absent(target)
        require(not await self.snapshot(target), f"Rename target contains physical history: {target}")
        self.assert_owner(fixture)
        self.assert_absent(target)
        old = fixture.current
        # For a normal rename, capture the complete source immediately before
        # the lifecycle change. Rapid Rename still retains its original prefix.
        if wait or self.timeline.latest_event(fixture.owner)["event_type"] != "rename":
            source = await self.recorded_snapshot(old)
            require(same_history_prefix(fixture.expected, source), "Source history changed before rename")
            fixture.expected = source
        self.assert_owner(fixture)
        self.assert_absent(target)
        self.registry.async_update_entity(old, new_entity_id=target)
        fixture.current = target
        await self.wait("Renamed Counter state", lambda: self.hass.states.get(target) is not None
                        and self.hass.states.get(old) is None)
        self.assert_owner(fixture)
        event = await self.wait("Rename Timeline event", lambda:
            (event := self.timeline.latest_event(fixture.owner))
            and event["event_type"] == "rename" and event["entity_id"] == target
            and event["previous_entity_id"] == old and event)
        await self.settle_registry()
        await self.log(f"RENAME {old} -> {target} event={event['id']}")
        if wait:
            await self.verify_migration(fixture, event)
        return event

    async def verify_migration(self, fixture, event):
        def completed():
            for row in self.journal.entries():
                if row["timeline_event_id"] != event["id"]:
                    continue
                require(row["status"] not in {"failed", "conflict", "ignored", "superseded", "no_source"},
                        f"Unexpected migration status: {row['status']}")
                return row if row["status"] == "completed" else None
            return None
        job = await self.wait("Worker migration completion", completed)
        await self.idle()
        self.assert_owner(fixture)
        snapshot = await self.recorded_snapshot(fixture.current, required=True)
        require(same_history_prefix(fixture.expected, snapshot), "Migrated field records differ (value/type/tags/timestamp/multiplicity)")
        for alias in fixture.aliases:
            if alias != fixture.current:
                require(not await self.snapshot(alias), f"Residual history under {alias}")
        rows = await self.read(self.backend.list_ledger_entries, fixture.owner)
        states = latest_segment_states(rows)
        require(bool(states) and all(row["registry_entry_id"] == fixture.owner
                and row["physical_entity_id"] == fixture.current
                and row["segment_state"] == "normal" and row["segment_revision"] >= 2
                for row in states.values()), "Incorrect effective Ledger ownership/location/revision")
        require(any(row["operation_id"] == job["operation_id"] for row in states.values()),
                "No segment revision for completed operation")
        # Newly recorded states under the target can legitimately add records.
        fixture.expected = snapshot
        await self.log(f"MIGRATION VERIFIED records={sum(snapshot.values())} segments={len(states)}")

    async def remove(self, fixture):
        self.assert_owner(fixture)
        snapshot = await self.recorded_snapshot(fixture.current)
        require(same_history_prefix(fixture.expected, snapshot) and bool(snapshot), "History changed before deletion")
        fixture.expected = snapshot
        self.assert_owner(fixture)
        self.registry.async_remove(fixture.current)
        self.assert_absent_registry_only(fixture.current)
        await self.wait("Counter removal", lambda: self.hass.states.get(fixture.current) is None)
        self.assert_absent(fixture.current)
        event = await self.wait("Deletion Timeline event", lambda:
            (event := self.timeline.latest_event(fixture.owner))
            and event["event_type"] == "delete" and event["entity_id"] == fixture.current and event)
        fixture.deleted_event = event
        await self.settle_registry()
        await self.log(f"DELETE entity={fixture.current} event={event['id']}")
        return event

    def assert_absent_registry_only(self, alias):
        require(alias in self.aliases and self.registry.async_get(alias) is None,
                "Test alias unexpectedly registered")

    async def decide(self, fixture, decision):
        event = fixture.deleted_event
        require(event is not None and event["registry_entry_id"] == fixture.owner
                and self.timeline.latest_event(fixture.owner) == event, "Deletion identity changed")
        self.assert_absent(fixture.current)
        async with async_history_operation(self.hass, self.trace, f"source=E2E action={decision}"):
            self.check()
            self.assert_absent(fixture.current)
            require(self.timeline.latest_event(fixture.owner) == event, "Stale deletion decision")
            require(await self.read(deletion_decision_state, self.backend, event) is None,
                    "Deletion decision already exists")
            lifecycle = self.timeline.lifecycle_events_through(fixture.owner, event["id"])
            plan = await async_run_write(self.hass, prepare_deletion_history, self.backend,
                                         event, lifecycle, self.journal.entries())
            require(bool(plan), "No proven segments for deletion decision")
            snapshots = {}
            for alias in fixture.aliases:
                self.assert_absent(alias)
                snapshots[alias] = await self.snapshot(alias)
                scopes = [item for item in plan if item["physical_entity_id"] == alias]
                require(snapshot_covers(snapshots[alias], scopes),
                        f"Deletion plan does not exactly cover test history: {alias}")
            require(all(item["physical_entity_id"] in fixture.aliases for item in plan),
                    "Deletion plan references a non-test alias")
            require(same_history_prefix(fixture.expected, snapshots[fixture.current]),
                    "Expected history missing from approved deletion plan")
            for item in plan:
                await self.read(assert_exclusive_scope, self.backend, item["physical_entity_id"],
                                item["start"], item["stop"], {item["segment_id"]})
            # Same durable admission API used by the native deletion Repair.
            require(await self.journal.async_enqueue_deletion_request({
                "event_id": event["id"], "registry_entry_id": fixture.owner,
                "storage_identity": self.storage_identity, "decision": decision,
                "approved": plan if decision == "delete" else [], "status": "queued",
            }, allow_new=lambda: self.timeline.latest_event(fixture.owner) == event
               and all(self.registry.async_get(alias) is None and self.hass.states.get(alias) is None
                       for alias in fixture.aliases)), "Deletion approval rejected")
        await self.log(f"DECISION QUEUED {decision} event={event['id']}")
        deadline = monotonic() + self.timeout
        while True:
            self.check()
            request = self.journal.deletion_request(self.storage_identity, event["id"])
            if request is not None:
                require(request["status"] == "queued", f"Deletion decision {request['status']}")
            elif await self.read(deletion_decision_state, self.backend, event) == f"{decision}_complete":
                break
            if monotonic() >= deadline:
                raise E2EFailure(f"Timeout: {decision} decision")
            await asyncio.sleep(E2E_POLL_INTERVAL)
        await self.idle()
        for alias in fixture.aliases:
            actual = await self.snapshot(alias)
            require(actual == (snapshots[alias] if decision == "keep" else Multiset()),
                    f"{decision} verification failed for {alias}")
        states = latest_segment_states(await self.read(self.backend.list_ledger_entries, fixture.owner))
        require(bool(states) and all(row["registry_entry_id"] == fixture.owner
                and row["segment_state"] == ("normal" if decision == "keep" else "deleted")
                and (decision != "delete" or row["record_count"] == 0)
                for row in states.values()), "Deletion Ledger state incorrect")
        await self.log(f"DECISION VERIFIED {decision} segments={len(states)}")

    async def keep(self, fixture):
        await self.remove(fixture)
        await self.decide(fixture, "keep")

    async def restore(self, fixture):
        await self.create(fixture, restore=True)
        require(same_history_prefix(fixture.expected, await self.snapshot(fixture.current)),
                "Restoration lost retained history")

    async def cleanup(self, fixture):
        if fixture.deleted_event is not None:
            await self.restore(fixture)
            # Ensure restoration's initial state and its associated fields reached
            # InfluxDB before closing the final interval.
            await self.generate(fixture, 901)
        await self.remove(fixture)
        await self.decide(fixture, "delete")
        await self.log(f"CLEANUP VERIFIED registry={fixture.owner}")

    def active_ids(self):
        return set(self.manager.record_counts) - set(self.manager.ignored_ids)

    async def scan(self, *, already_requested=False):
        if not already_requested:
            await self.idle()
            require(self.manager.request_scan(), "Orphanic scan rejected")
        started = monotonic()
        await self.wait("Orphanic scan completion", lambda: self.manager.scan_status != "scanning")
        require(self.manager.scan_status == "complete", f"Orphanic scan status: {self.manager.scan_status}")
        await self.log(f"SCAN VERIFIED wait={monotonic() - started:.3f}s")

    async def verify_orphan(self, fixture):
        await self.scan()
        require(fixture.current in self.active_ids(), "Orphanic did not detect test entity")
        count = self.manager.record_counts[fixture.current]
        require(count == sum((await self.snapshot(fixture.current)).values()), "Orphanic record count differs")

    async def scenario(self, name):
        self.preflight()
        unsubscribe = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self.capture_recording)
        try:
            return await self._scenario(name)
        finally:
            unsubscribe()

    async def _scenario(self, name):
        self.settling_delay = (E2E_RAPID_SETTLING_DELAY if name == "migration_rapid_rename"
                               else E2E_SETTLING_DELAY)
        fixture = await self.allocate()
        await self.create(fixture)
        await self.generate(fixture, 100)
        if name.startswith("migration_"):
            if name in {"migration_rename", "migration_repeated_rename", "migration_rename_back"}:
                await self.rename(fixture, fixture.aliases[1])
                if name != "migration_rename":
                    await self.generate(fixture, 200)
                    await self.rename(fixture, fixture.aliases[2])
                if name == "migration_rename_back":
                    await self.generate(fixture, 300)
                    await self.rename(fixture, fixture.aliases[0])
            elif name == "migration_rapid_rename":
                # Keep the pair of Registry events rapid, but prevent the test's
                # final analysis from racing the intermediate alias's async recording.
                delays = self.journal.diagnostic_delays
                require(delays is not None and fixture.owner in delays, "Missing fixture timing scope")
                previous_delay = delays[fixture.owner]
                delays[fixture.owner] = 3600
                try:
                    first = await self.rename(fixture, fixture.aliases[1], wait=False)
                    first_job = next((row for row in self.journal.entries()
                                      if row["timeline_event_id"] == first["id"]), None)
                    require(first_job is not None and first_job["status"] in {"pending", "retry", "analyzing", "ready"},
                            "Intermediate rename already executed")
                    intermediate_alias = fixture.current
                    final = await self.rename(fixture, fixture.aliases[2], wait=False)
                    intermediate = await self.recorded_snapshot(intermediate_alias, required=True)
                    fixture.expected += intermediate
                finally:
                    delays[fixture.owner] = previous_delay
                await self.verify_migration(fixture, final)
                prior = next(row for row in self.journal.entries() if row["timeline_event_id"] == first["id"])
                require(prior["status"] == "superseded", "Intermediate rename was not superseded")
            elif name in {"migration_keep", "migration_restore", "migration_restore_rename"}:
                await self.keep(fixture)
                if name != "migration_keep":
                    await self.restore(fixture)
                    await self.generate(fixture, 200)
                    if name == "migration_restore_rename":
                        await self.rename(fixture, fixture.aliases[1])
            elif name != "migration_delete":
                raise E2EFailure("Unknown migration scenario")
            await self.cleanup(fixture)
        else:
            await self.keep(fixture)
            second = None
            if name == "orphanic_clear_selected":
                second = await self.allocate()
                await self.create(second)
                await self.generate(second, 400)
                await self.keep(second)
            await self.verify_orphan(fixture)
            if name == "orphanic_ignore":
                require(await self.manager.async_ignore([fixture.current]), "Ignore rejected")
                require(fixture.current in self.manager.ignored_ids and fixture.current not in self.active_ids(),
                        "Ignore state incorrect")
                require(await self.manager.async_unignore([fixture.current]), "Unignore rejected")
                await self.scan(already_requested=True)
                require(fixture.current in self.active_ids() and fixture.current not in self.manager.ignored_ids,
                        "Unignore did not restore active record")
            elif name == "orphanic_clear":
                await self.manager.async_clear_scan(source="E2E")
                require(not self.manager.record_counts and self.manager.scan_status == "not_scanned",
                        "Clear Scan did not clear cache")
                await self.verify_orphan(fixture)
            elif name == "orphanic_clear_selected":
                require(second.current in self.active_ids(), "Second orphan missing")
                require(await self.manager.async_clear_records([fixture.current]), "Clear selected rejected")
                require(fixture.current not in self.active_ids() and second.current in self.active_ids(),
                        "Clear selected changed the wrong records")
                await self.verify_orphan(fixture)
            elif name == "orphanic_restore":
                await self.restore(fixture)
                await self.scan()
                require(fixture.current not in self.manager.record_counts, "Restored entity remains orphaned")
                await self.generate(fixture, 200)
            elif name == "orphanic_invalidation":
                second = await self.allocate()
                await self.create(second)
                await self.generate(second, 400)
                require(not self.manager.record_counts and self.manager.scan_status == "not_scanned",
                        "Registry creation did not invalidate scan")
                await self.verify_orphan(fixture)
                require(second.current not in self.manager.record_counts, "Live entity reported as orphaned")
            elif name != "orphanic_scan":
                raise E2EFailure("Unknown Orphanic scenario")
            await self.cleanup(fixture)
            if second is not None:
                await self.cleanup(second)
            await self.scan()
            require(not (self.aliases & set(self.manager.record_counts)),
                    "Cleaned test IDs remain in Orphanic scan")
        return {"fixtures": len(self.fixtures), "cleanup_verified": True,
                "aliases": sorted(self.aliases)}


async def async_run_e2e(hass, entry, trace, test):
    """Run the single E2E suite with temporary, fixture-specific timing."""
    loaded = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    journal = loaded["journal"] if loaded else None
    if journal is None:
        return await _async_run_e2e(hass, entry, trace, test)
    require(journal.diagnostic_delays is None, "E2E timing scope already active")
    journal.diagnostic_delays = {}
    try:
        return await _async_run_e2e(hass, entry, trace, test)
    finally:
        journal.diagnostic_delays = None


async def _async_run_e2e(hass, entry, trace, test):
    run_id = uuid4().hex[:12]
    results = {}
    stopped = False
    started = monotonic()
    names = E2E_TEST_NAMES if test == "all" else E2E_GROUPS[test]
    for name in names:
        begin = monotonic()
        suite = None
        if stopped:
            results[name] = {"result": "SKIP", "reason": "previous_test_not_passed"}
            continue
        await trace.async_write(f"E2E run={run_id} START test={name}")
        try:
            suite = LiveSuite(hass, entry, trace, run_id)
            details = await suite.scenario(name)
            result = {"result": "PASS", **details}
        except asyncio.CancelledError:
            await trace.async_write(f"E2E run={run_id} CANCELLED test={name} fixtures_retained=True")
            raise
        except E2ESkip as err:
            result = {"result": "SKIP", "reason": str(err)}
        except E2EFailure as err:
            result = {"result": "FAIL", "reason": str(err)}
        except Exception as err:
            result = {"result": "ERROR", "reason": type(err).__name__}
        if result["result"] != "PASS":
            stopped = True
            if suite is not None and suite.aliases:
                result["retained_aliases"] = sorted(suite.aliases)
                result["cleanup_verified"] = False
        result["elapsed_seconds"] = round(monotonic() - begin, 3)
        results[name] = result
        await trace.async_write(f"E2E run={run_id} {result['result']} test={name} "
                                f"elapsed={result['elapsed_seconds']}s reason={result.get('reason', '-')}")
    counts = {status: sum(row["result"] == status for row in results.values())
              for status in ("PASS", "FAIL", "SKIP", "ERROR")}
    status = next((value for value in ("ERROR", "FAIL", "SKIP") if counts[value]), "PASS")
    summary = {"run_id": run_id, "test": test, "result": status, "total": len(results),
               "passed": counts["PASS"], "failed": counts["FAIL"], "skipped": counts["SKIP"],
               "errors": counts["ERROR"], "elapsed_seconds": round(monotonic() - started, 3),
               "tests": results}
    await trace.async_write(f"E2E run={run_id} DONE {status} passed={counts['PASS']}/{len(results)}")
    return summary
