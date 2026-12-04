"""Orphanic scan availability diagnostic."""

from datetime import timedelta

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory

from .const import DOMAIN
from .orphanic.manager import OrphanicManager

SCAN_INTERVAL = timedelta(seconds=5)


async def async_setup_entry(hass, entry, async_add_entities):
    manager = hass.data[DOMAIN][entry.entry_id].get("orphanic")
    if isinstance(manager, OrphanicManager):
        async_add_entities([OrphanicBlockedSensor(entry, manager)])


class OrphanicBlockedSensor(BinarySensorEntity):
    """Expose the actual scan gate; never use HA sensor state for control."""

    _attr_has_entity_name = True
    _attr_name = "Blocked by Migrator"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _unrecorded_attributes = frozenset({"description"})
    _description = "Indicates whether Migrator currently prevents an Orphanic scan. Check reason for details; use this sensor to run scans only when unblocked."
    _attr_icon = "mdi:lock-alert-outline"

    def __init__(self, entry, manager):
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_orphanic_blocked_by_migrator"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")},
            "name": "Orphanic",
            "manufacturer": "Combinatix",
        }

    async def async_update(self):
        reason = self._manager.blocked_reason
        self._attr_is_on = reason is not None
        self._attr_extra_state_attributes = {"description": self._description, "reason": reason}
