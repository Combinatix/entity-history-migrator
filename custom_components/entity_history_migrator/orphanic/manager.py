"""Orphanic: backend-agnostic, read-only orphan inventory.

Orphanic compares history returned by the database backend against the live
Home Assistant Entity Registry and live State Machine. It never examines migration Timeline, Journal
or Ledger, and never implements backend-specific queries.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
from collections.abc import Callable
from typing import Any, TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from ..backends.base import HistoryBackend
from ..const import DOMAIN, ORPHANIC_SCHEMA_VERSION, ORPHANIC_STORAGE_KEY
from ..helpers import format_timestamp

if TYPE_CHECKING:
    from ..trace import TraceLog

_LOGGER = logging.getLogger(__package__)
_STORE_VERSION = ORPHANIC_SCHEMA_VERSION
_STORE_KEY = ORPHANIC_STORAGE_KEY
_ISSUE_ID = "orphanic_detection"


def _current_entity_ids(hass: HomeAssistant) -> set[str]:
    """Include registered (even disabled) and live unregistered entities."""
    registry = er.async_get(hass)
    return set(registry.entities) | set(hass.states.async_entity_ids())


class OrphanicManager:
    """Owns only Orphanic scan results and an independent ignore list."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        backend: HistoryBackend,
        *,
        trace: TraceLog | None = None,
        scan_gate: Callable[[], str | None] | None = None,
        store: Store[dict[str, Any]] | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self._backend = backend
        self._trace = trace
        self._scan_gate = scan_gate
        self._store: Store[dict[str, Any]] = (
            store if store is not None else Store(hass, _STORE_VERSION, _STORE_KEY)
        )
        self._records: dict[str, dict[str, Any]] = {}
        self._ignored: set[str] = set()
        self._last_scan: str | None = None
        self._last_error: str | None = None
        self._last_request_blocked = False
        # Serialize cache changes with Ignore List edits and their persistence.
        self._state_lock = asyncio.Lock()
        self._scan_generation = 0
        self._clear_pending = 0
        self._scan_task: asyncio.Task[None] | None = None
        # Reuse the backend's canonical storage identity; do not duplicate
        # connection configuration or fingerprint logic in Orphanic.
        self._storage_identity = backend.storage_identity

    async def _async_trace(self, message: str) -> None:
        """Log Orphanic actions without changing their result on trace I/O failure."""
        if self._trace is not None:
            try:
                await self._trace.async_write(message, module="Orphanic")
            except Exception:
                _LOGGER.exception("Could not write Orphanic trace")

    @property
    def ignored_ids(self) -> list[str]:
        return sorted(self._ignored)

    @property
    def active_records(self) -> list[dict[str, Any]]:
        return [
            self._records[entity_id]
            for entity_id in sorted(self._records)
            if entity_id not in self._ignored
        ]

    @property
    def record_counts(self) -> dict[str, int]:
        """Counts from the last successful inventory, including ignored IDs."""
        return {
            entity_id: count
            for entity_id, record in self._records.items()
            if isinstance(count := record.get("record_count"), int)
            and not isinstance(count, bool) and count >= 0
        }

    @property
    def active_count(self) -> int:
        return len(self.active_records)

    @property
    def ignored_count(self) -> int:
        return len(self._ignored)

    @property
    def last_scan(self) -> str | None:
        return self._last_scan

    @property
    def blocked_reason(self) -> str | None:
        return self._scan_gate() if self._scan_gate is not None else None

    @property
    def scan_status(self) -> str:
        if self._scan_task and not self._scan_task.done():
            return "scanning"
        if self._last_request_blocked:
            return "blocked"
        return "error" if self._last_error else ("complete" if self._last_scan else "not_scanned")

    async def async_load(self) -> None:
        """Load only the persistent Ignore List; every session starts unscanned."""
        # Remove a leftover persistent Repair even if the store is absent or
        # belongs to another database. No cached scan survives a reload.
        self.sync_issue()
        data = await self._store.async_load()
        if not isinstance(data, dict) or data.get("storage_identity") != self._storage_identity:
            return
        ids = data.get("ignored", [])
        if isinstance(ids, list):
            self._ignored = {item for item in ids if isinstance(item, str)}
        # One-time cleanup of the 0.8.14 store format. Keep the same key and
        # storage version; never load the old records or timestamp into RAM.
        if "records" in data or "last_scan" in data:
            try:
                async with self._state_lock:
                    await self._async_save()
            except Exception:
                _LOGGER.exception("Could not remove legacy Orphanic scan cache from storage")

    async def _async_save(self) -> None:
        """Persist only Ignore List and database identity under _state_lock."""
        await self._store.async_save({
            "storage_identity": self._storage_identity,
            "ignored": sorted(self._ignored),
        })

    def sync_issue(self) -> None:
        """Maintain exactly one Repairs issue for all nonignored orphans."""
        if self.active_count == 0:
            ir.async_delete_issue(self.hass, DOMAIN, _ISSUE_ID)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            _ISSUE_ID,
            is_fixable=True,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="orphanic_detection",
            translation_placeholders={
                "count": str(self.active_count),
                "last_scan": format_timestamp(self._last_scan),
            },
            data={"entry_id": self.entry.entry_id, "repair_type": "orphanic"},
        )

    def request_scan(self) -> bool:
        """Queue a background scan; repeated presses cannot overlap scans."""
        if self._clear_pending or (self._scan_task and not self._scan_task.done()):
            return False
        if reason := self.blocked_reason:
            self._last_request_blocked = True
            _LOGGER.info("Orphanic scan blocked: %s", reason)
            return False
        self._last_error = None
        self._last_request_blocked = False
        self._scan_task = self.entry.async_create_background_task(
            self.hass, self._async_scan(self._scan_generation), "Orphanic inventory scan"
        )
        return True

    async def _async_scan(self, generation: int) -> None:
        """Only a completed query may replace the previous confirmed result."""
        await self._async_trace("SCAN START")
        try:
            if generation != self._scan_generation:
                await self._async_trace("SCAN DISCARDED reason=Clear Scan")
                return
            if reason := self.blocked_reason:
                self._last_request_blocked = True
                await self._async_trace(f"SCAN BLOCKED reason={reason}")
                return
            inventory = await self.hass.async_add_executor_job(
                self._backend.list_physical_history
            )
            async with self._state_lock:
                # The query may have outlived Clear Scan or a registry change.
                if generation != self._scan_generation:
                    await self._async_trace("SCAN DISCARDED reason=Clear Scan")
                    return
                if reason := self.blocked_reason:
                    self._last_request_blocked = True
                    await self._async_trace(f"SCAN DISCARDED reason={reason}")
                    return
                current_ids = _current_entity_ids(self.hass)
                new_orphans = {
                    entity_id: record for entity_id, record in inventory.items()
                    if entity_id not in current_ids
                }
                # Scan results are session-local; no disk write or await
                # between generation validation and publication.
                self._records = new_orphans
                self._last_scan = datetime.now(UTC).isoformat()
                self.sync_issue()
                ignored_count = self.ignored_count
            _LOGGER.info(
                "Orphanic scan complete: %s physical IDs, %s orphaned, %s ignored",
                len(inventory), len(new_orphans), ignored_count,
            )
            await self._async_trace(
                f"SCAN COMPLETE physical_ids={len(inventory)} "
                f"orphans={len(new_orphans)} ignored={ignored_count}"
            )
        except Exception as err:  # noqa: BLE001 - never destroy a valid scan on failure
            if generation != self._scan_generation:
                await self._async_trace(f"SCAN DISCARDED reason=Clear Scan error={type(err).__name__}")
                return
            self._last_error = str(err)
            _LOGGER.exception("Orphanic scan failed; previous results preserved")
            await self._async_trace(f"SCAN FAILED error={type(err).__name__}: {err}")

    async def async_clear_scan(self, *, source: str = "manual") -> None:
        """Invalidate all scan results without modifying history or Ignore List."""
        # Invalidate an in-flight query before waiting for any Ignore List edit.
        self._scan_generation += 1
        self._clear_pending += 1
        try:
            async with self._state_lock:
                count = len(self._records)
                self._records = {}
                self._last_scan = None
                self._last_error = None
                self._last_request_blocked = False
                self.sync_issue()
            await self._async_trace(f"CLEAR SCAN source={source} cleared_records={count}")
        finally:
            self._clear_pending -= 1

    async def async_ignore(self, entity_ids: list[str]) -> bool:
        """Add currently detected orphan IDs to the independent ignore list."""
        async with self._state_lock:
            selected = set(entity_ids)
            if self._clear_pending or not selected or not selected.issubset(set(self._records) - self._ignored):
                return False
            previous = set(self._ignored)
            self._ignored.update(selected)
            try:
                await self._async_save()
            except Exception:
                self._ignored = previous
                raise
            self.sync_issue()
        await self._async_trace(f"IGNORE count={len(selected)} ids={','.join(sorted(selected))}")
        return True

    async def async_unignore(self, entity_ids: list[str]) -> bool:
        """Remove selected ignored IDs; a new scan can expose them again."""
        async with self._state_lock:
            selected = set(entity_ids)
            if not selected or not selected.issubset(self._ignored):
                return False
            previous = set(self._ignored)
            self._ignored.difference_update(selected)
            try:
                await self._async_save()
            except Exception:
                self._ignored = previous
                raise
            self.sync_issue()
        self.request_scan()
        await self._async_trace(f"REMOVE IGNORE count={len(selected)} ids={','.join(sorted(selected))}")
        return True

    async def async_clear_records(self, entity_ids: list[str]) -> bool:
        """Discard only selected active cached IDs, not ignored IDs or history."""
        async with self._state_lock:
            if self._clear_pending or (self._scan_task and not self._scan_task.done()):
                return False
            selected = set(entity_ids)
            if not selected or not selected.issubset(set(self._records) - self._ignored):
                return False
            self._records = {
                key: value for key, value in self._records.items()
                if key not in selected
            }
            self.sync_issue()
        await self._async_trace(f"CLEAR RECORDS count={len(selected)} ids={','.join(sorted(selected))}")
        return True

    def remove_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, _ISSUE_ID)
