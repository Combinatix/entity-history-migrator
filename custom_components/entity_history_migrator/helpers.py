"""Small shared Home Assistant helpers."""

from __future__ import annotations

from homeassistant.components.sensor import UNIT_CONVERTERS
from homeassistant.util import dt as dt_util


def unit_classes(unit: str) -> set[str]:
    """Return every HA conversion class that recognizes this unit."""
    return {
        converter.UNIT_CLASS
        for converter in UNIT_CONVERTERS.values()
        if unit in converter.VALID_UNITS
    }


def format_timestamp(value: str | None) -> str:
    """Format a display timestamp using Home Assistant's local timezone."""
    if not value:
        return "—"
    try:
        parsed = dt_util.parse_datetime(value)
        if parsed is not None:
            return dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z")
    except (TypeError, ValueError):
        pass
    return "Unavailable"
