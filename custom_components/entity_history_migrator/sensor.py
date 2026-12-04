"""Diagnostic sensors for Entity History Migrator."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .migrator.journal import ProcessingJournal
from .migrator.timeline import EntityTimeline
from .orphanic.manager import OrphanicManager
from .migrator.status import diagnostic_counts
from homeassistant.helpers import entity_registry as er

SCAN_INTERVAL = timedelta(seconds=5)


_SENSOR_DEFINITIONS = (
    ("queued", "Queued migrations", "mdi:timer-sand"),
    ("completed", "Completed migrations", "mdi:check-circle-outline"),
    ("skipped", "Skipped migrations", "mdi:skip-next"),
    ("failed", "Failed migrations", "mdi:alert-octagon-outline"),
)

_MIGRATOR_DESCRIPTIONS = {
    "queued": "Number of pending and running migration jobs. Zero indicates an empty migration queue; conflicts are reported separately in Repairs.",
    "completed": "Total completed migration revisions retained in the journal. Use to monitor successful migrations over time.",
    "skipped": "Total retained migration revisions ignored or found to have no source history. Use to monitor migrations that needed no further processing.",
    "failed": "Number of current migration revisions that failed. A nonzero value indicates that investigation is needed; these failures are not automatically retried.",
}

_ORPHANIC_DESCRIPTIONS = {
    "orphaned": "Number of currently reported nonignored orphaned Entity IDs in the session scan cache. Unknown until a successful scan; Clear removes findings until the next scan.",
    "ignored": "Number of Entity IDs in the persistent Ignore List. Manage the list in Configure > Orphanic — Manage Ignore List.",
}

_RETIRED_KEYS = ("ready", "conflicts", "approved", "ignored", "no_source")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up diagnostic count sensors."""
    registry = er.async_get(hass)
    for key in _RETIRED_KEYS:
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
        if entity_id is not None:
            registry.async_remove(entity_id)
    data = hass.data[DOMAIN][entry.entry_id]
    journal: ProcessingJournal = data["journal"]
    timeline: EntityTimeline = data["timeline"]

    sensors = [
        MigratorCountSensor(entry, journal, timeline, key, name, icon)
        for key, name, icon in _SENSOR_DEFINITIONS
    ]
    orphanic = data.get("orphanic")
    if isinstance(orphanic, OrphanicManager):
        sensors.extend([
            OrphanicCountSensor(entry, orphanic, "orphaned", "Orphaned entities", "mdi:database-alert"),
            OrphanicCountSensor(entry, orphanic, "ignored", "Ignored entities", "mdi:database-minus"),
            OrphanicLastScanSensor(entry, orphanic),
            OrphanicStatusSensor(entry, orphanic),
        ])
    async_add_entities(sensors)


class MigratorCountSensor(SensorEntity):
    """One current processing-state counter."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"description"})

    def __init__(
        self,
        entry: ConfigEntry,
        journal: ProcessingJournal,
        timeline: EntityTimeline,
        key: str,
        name: str,
        icon: str,
    ) -> None:
        self._journal = journal
        self._timeline = timeline
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": "Migrator", "manufacturer": "Combinatix"}
        self._attr_name = name
        self._attr_icon = icon
        self._attr_native_value = 0
        self._attr_extra_state_attributes = {"description": _MIGRATOR_DESCRIPTIONS[key]}

    async def async_update(self) -> None:
        """Refresh the count from persistent journal state."""
        self._attr_native_value = diagnostic_counts(self._journal, self._timeline)[self._key]


class OrphanicCountSensor(SensorEntity):
    """Number of current Orphanic findings or ignored Entity IDs."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"description"})

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager, key: str, name: str, icon: str) -> None:
        self._manager = manager
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_orphanic_{key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_extra_state_attributes = {"description": _ORPHANIC_DESCRIPTIONS[key]}
        self._attr_device_info = {"identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")}, "name": "Orphanic", "manufacturer": "Combinatix"}

    async def async_update(self) -> None:
        if self._key == "orphaned":
            self._attr_native_value = (
                self._manager.active_count if self._manager.last_scan is not None else None
            )
        else:
            self._attr_native_value = self._manager.ignored_count


class OrphanicLastScanSensor(SensorEntity):
    """Show the UTC timestamp of the last completed Orphanic scan."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"description"})
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Last scan"
    _attr_icon = "mdi:clock-check-outline"
    _attr_extra_state_attributes = {
        "description": "Time of the last successful scan in this integration session. Unknown after restart, reload or Clear Scan.",
    }

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_orphanic_last_scan"
        self._attr_device_info = {"identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")}, "name": "Orphanic", "manufacturer": "Combinatix"}

    async def async_update(self) -> None:
        from datetime import datetime
        value = self._manager.last_scan
        self._attr_native_value = datetime.fromisoformat(value) if value else None


class OrphanicStatusSensor(SensorEntity):
    """Current status of the manually requested Orphanic inventory."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"description"})
    _attr_name = "Scan status"
    _attr_icon = "mdi:database-clock"
    _attr_extra_state_attributes = {
        "description": "Status of the latest scan request: not_scanned, scanning, complete, blocked or error. Use to monitor scan progress and outcomes.",
    }

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_orphanic_scan_status"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")},
            "name": "Orphanic",
            "manufacturer": "Combinatix",
        }

    async def async_update(self) -> None:
        self._attr_native_value = self._manager.scan_status
