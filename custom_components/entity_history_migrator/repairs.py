"""Home Assistant Repairs platform entry point."""

from __future__ import annotations

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant

from .migrator.repairs import EntityDeletionRepairFlow, HistoryConflictRepairFlow


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the appropriate conflict or deletion Repair flow."""
    if data and data.get("repair_type") == "storage_schema":
        from .storage_reset import StorageResetRepairFlow
        return StorageResetRepairFlow()
    if data and data.get("repair_type") == "deletion":
        return EntityDeletionRepairFlow()
    if data and data.get("repair_type") == "orphanic":
        from .orphanic.repairs import OrphanicRepairFlow
        return OrphanicRepairFlow()
    return HistoryConflictRepairFlow()
