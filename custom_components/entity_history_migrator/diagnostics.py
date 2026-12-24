"""Diagnostics support for Entity History Migrator."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_BACKEND_TYPE, DOMAIN, VERSION

_TO_REDACT = {"token"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return a compact, credential-redacted diagnostic snapshot."""
    loaded = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    eventor = loaded.get("eventor")
    backend = loaded.get("backend")
    monitoring = loaded.get("monitoring")
    counts = await eventor.async_get_counts() if eventor is not None else {}

    return {
        "version": VERSION,
        "backend_type": getattr(backend, "backend_type", entry.data.get(CONF_BACKEND_TYPE)),
        "backend_target": getattr(backend, "target_name", None),
        "write_enabled": getattr(backend, "write_enabled", False),
        "config_entry_data": async_redact_data(dict(entry.data), _TO_REDACT),
        "options": dict(entry.options),
        "timeline_events": counts.get("timeline_events"),
        "monitoring_events": counts.get("monitoring_events"),
        "monitoring_healthy": eventor.monitoring_healthy if eventor is not None else None,
        "monitoring_last_seen": monitoring.last_seen if monitoring is not None else None,
        "journal_revisions": counts.get("journal_revisions"),
        "current_summary": eventor.summary() if eventor is not None else None,
    }
