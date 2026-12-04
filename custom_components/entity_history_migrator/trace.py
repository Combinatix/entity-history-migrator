"""Shared diagnostic trace for Entity History Migrator."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import os
from pathlib import Path

from homeassistant.core import HomeAssistant

from .const import TRACE_LOG_FILENAME, TRACE_LOG_MAX_BYTES

# Retain the original logger name for existing HA logger configuration.
_LOGGER = logging.getLogger(f"{__package__}.engine.worker")


class TraceLog:
    """Detailed trace for HA debug logging and the optional disk audit file.

    Home Assistant debug logging and the disk trace are intentionally separate:
    the standard HA action controls `_LOGGER.debug()`, while the integration
    option controls `/config/entity_history_migrator.log`. This keeps normal
    operation quiet but still allows a persistent trace without changing HA's
    global logging level.
    """

    def __init__(self, hass: HomeAssistant, *, write_file: bool = False) -> None:
        self._hass = hass
        self._write_file = write_file
        self._path = Path(hass.config.path(TRACE_LOG_FILENAME))
        self._lock = asyncio.Lock()

    async def async_write(self, message: str, *, module: str = "Migrator") -> None:
        """Emit one trace line to HA debug and optionally to the disk trace."""
        _LOGGER.debug("[%s] %s", module, message)
        if not self._write_file:
            return

        line = f"{datetime.now(UTC).isoformat()} [{module}] {message}\n"
        async with self._lock:
            await self._hass.async_add_executor_job(self._write, line)

    def _write(self, line: str) -> None:
        """Blocking file write executed in HA executor."""
        if self._path.exists() and self._path.stat().st_size >= TRACE_LOG_MAX_BYTES:
            rotated = Path(f"{self._path}.1")
            try:
                rotated.unlink(missing_ok=True)
                os.replace(self._path, rotated)
            except OSError:
                pass

        with self._path.open("a", encoding="utf-8", newline="") as file:
            file.write(line)
