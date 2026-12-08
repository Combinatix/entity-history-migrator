"""Shared diagnostic trace for Entity History Migrator."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime
import logging
import os
from pathlib import Path
from threading import Lock

from homeassistant.core import HomeAssistant

from .const import DOMAIN, TRACE_LOG_FILENAME, TRACE_LOG_MAX_BYTES

# Retain the original logger name for existing HA logger configuration.
_LOGGER = logging.getLogger(f"{__package__}.engine.worker")


# Only the active protected operation supplies an executor-side Ledger trace.
HISTORY_TRACE: ContextVar[tuple[TraceLog | None, str] | None] = ContextVar(
    "ehm_history_trace", default=None
)


def trace_ledger_event(event: str, entry, *, error: str = "") -> None:
    """Trace metadata writes with the same operation ID as the history lock."""
    context = HISTORY_TRACE.get()
    if context is None:
        return
    trace, operation = context
    if trace is None:
        return
    message = (
        f"{event} op={operation} registry={entry['registry_entry_id']} "
        f"event={entry['timeline_event_id']} record={entry['record_id']} "
        f"operation={entry['operation_id']} type={entry['record_type']} "
        f"segment={entry['segment_id']} revision={entry['segment_revision']} "
        f"state={entry['segment_state']} marker={entry['marker']} logical={entry['logical_entity_id']} "
        f"physical={entry['physical_entity_id']} "
        f"start={entry['start']} stop={entry['stop']} records={entry['record_count']}"
    )
    if error:
        message += f" error_type={error}"
    trace.sync_write(message)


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
        self._file_lock = hass.data.setdefault(f"{DOMAIN}.trace_file_lock", Lock())

    async def async_write(self, message: str, *, module: str = "Migrator") -> None:
        """Emit one trace line to HA debug and optionally to the disk trace."""
        _LOGGER.debug("[%s] %s", module, message)
        if not self._write_file:
            return

        line = f"{datetime.now(UTC).isoformat()} [{module}] {message}\n"
        async with self._lock:
            work = self._hass.async_add_executor_job(self._write, line)
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                while not work.done():
                    try:
                        await asyncio.shield(work)
                    except asyncio.CancelledError:
                        continue
                    except Exception:
                        break
                if not work.cancelled() and work.exception() is not None:
                    _LOGGER.warning("EHM trace write failed during cancellation")
                raise
            except Exception:  # noqa: BLE001
                self.log_failure()

    @staticmethod
    def log_failure() -> None:
        _LOGGER.warning("Could not write EHM diagnostic trace", exc_info=True)

    def sync_write(self, message: str, *, module: str = "Migrator") -> None:
        """Write from the executor; share the file lock with async trace writes."""
        _LOGGER.debug("[%s] %s", module, message)
        if self._write_file:
            try:
                self._write(f"{datetime.now(UTC).isoformat()} [{module}] {message}\n")
            except Exception:  # noqa: BLE001
                self.log_failure()

    def _write(self, line: str) -> None:
        """Blocking file write; serialize rotation across threads and reloads."""
        with self._file_lock:
            self._write_locked(line)

    def _write_locked(self, line: str) -> None:
        if self._path.exists() and self._path.stat().st_size >= TRACE_LOG_MAX_BYTES:
            rotated = Path(f"{self._path}.1")
            try:
                rotated.unlink(missing_ok=True)
                os.replace(self._path, rotated)
            except OSError:
                pass

        with self._path.open("a", encoding="utf-8", newline="") as file:
            file.write(line)
