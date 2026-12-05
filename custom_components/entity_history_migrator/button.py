"""Manual Orphanic inventory button for Entity History Migrator."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .orphanic.manager import OrphanicManager


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose the manual scan in the standard Home Assistant device UI."""
    manager = hass.data[DOMAIN][entry.entry_id].get("orphanic")
    if isinstance(manager, OrphanicManager):
        async_add_entities([
            OrphanicScanButton(entry, manager),
            OrphanicClearScanButton(entry, manager),
        ])


class OrphanicScanButton(ButtonEntity):
    """Run an independent read-only orphan inventory on request."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Scan"
    _attr_icon = "mdi:database-search"
    _unrecorded_attributes = frozenset({"description"})
    _attr_extra_state_attributes = {
        "description": "Requests a read-only scan of database history for orphaned Entity IDs. Use button.press in automations; check Scan status for the outcome.",
    }

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_orphanic_scan"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")},
            "name": "Orphanic",
            "manufacturer": "Combinatix",
        }

    async def async_press(self) -> None:
        """Queue a scan; a second press during a scan is ignored."""
        self._manager.request_scan()


class OrphanicClearScanButton(ButtonEntity):
    """Clear all cached Orphanic scan results."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "Clear Scan"
    _attr_icon = "mdi:database-remove-outline"
    _unrecorded_attributes = frozenset({"description"})
    _attr_extra_state_attributes = {
        "description": "Clears all cached scan results and resets Last scan and Scan status. Preserves the Ignore List and database history; does not start another scan.",
    }

    def __init__(self, entry: ConfigEntry, manager: OrphanicManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry.entry_id}_orphanic_clear_scan"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, f"{entry.entry_id}_orphanic")},
            "name": "Orphanic",
            "manufacturer": "Combinatix",
        }

    async def async_press(self) -> None:
        """Invalidate the scan cache, including any in-flight scan."""
        await self._manager.async_clear_scan()
