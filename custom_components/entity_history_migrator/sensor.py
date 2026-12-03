"""Diagnostic sensors for Entity History Migrator."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .engine.journal import ProcessingJournal
from .engine.timeline import EntityTimeline
from .orphanic import OrphanicManager
from .migrator_status import diagnostic_counts
from homeassistant.helpers import entity_registry as er

SCAN_INTERVAL = timedelta(seconds=5)


_SENSOR_DEFINITIONS = (
    ("queued", "Queued migrations", "mdi:timer-sand"),
    ("completed", "Completed migrations", "mdi:check-circle-outline"),
    ("skipped", "Skipped migrations", "mdi:skip-next"),
    ("failed", "Failed migrations", "mdi:alert-octagon-outline"),
)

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

    async def async_update(self) -> None:
        """Refresh the count from persistent journal state."""
        self._attr_native_value = diagnostic_counts(self._journal, self._timeline)[self._key]


class OrphanicCountSensor(SensorEntity):
    """Number of current Orphanic findings or ignored Entity IDs."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager, key: str, name: str, icon: str) -> None:
        self._manager = manager
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_orphanic_{key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_info = {"identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")}, "name": "Orphanic", "manufacturer": "Combinatix"}

    async def async_update(self) -> None:
        self._attr_native_value = self._manager.active_count if self._key == "orphaned" else self._manager.ignored_count


class OrphanicLastScanSensor(SensorEntity):
    """Show the UTC timestamp of the last completed Orphanic scan."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_name = "Last scan"
    _attr_icon = "mdi:clock-check-outline"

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
    _attr_name = "Scan status"
    _attr_icon = "mdi:database-clock"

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
