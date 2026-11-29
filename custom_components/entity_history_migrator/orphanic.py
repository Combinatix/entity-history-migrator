"""Orphanic: backend-agnostic, read-only orphan inventory.

Orphanic compares history returned by the database backend against the live
Home Assistant Entity Registry. It never examines migration Timeline, Journal
or Ledger, and never implements backend-specific queries.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import re
from collections import Counter
from typing import Any

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import selector
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .backends.base import HistoryBackend
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.orphanic"
_ISSUE_ID = "orphanic_detection"


def _format_time(value: str | None) -> str:
    """Format an Influx timestamp using the configured HA timezone."""
    if not value:
        return "—"
    try:
        parsed = dt_util.parse_datetime(value)
        return dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z") if parsed else "—"
    except (TypeError, ValueError):
        return "—"


class OrphanicManager:
    """Owns only Orphanic scan results and an independent ignore list."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        backend: HistoryBackend,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self._backend = backend
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY)
        self._records: dict[str, dict[str, Any]] = {}
        self._ignored: set[str] = set()
        self._last_scan: str | None = None
        self._last_error: str | None = None
        self._store_lock = asyncio.Lock()
        self._scan_task: asyncio.Task[None] | None = None
        # Reuse the backend's canonical storage identity; do not duplicate
        # connection configuration or fingerprint logic in Orphanic.
        self._storage_identity = backend.storage_identity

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
    def active_count(self) -> int:
        return len(self.active_records)

    @property
    def ignored_count(self) -> int:
        return len(self._ignored)

    @property
    def last_scan(self) -> str | None:
        return self._last_scan

    @property
    def scan_status(self) -> str:
        if self._scan_task and not self._scan_task.done():
            return "scanning"
        return "error" if self._last_error else ("complete" if self._last_scan else "not_scanned")

    async def async_load(self) -> None:
        """Load Orphanic state; never import migration state."""
        data = await self._store.async_load()
        if not isinstance(data, dict) or data.get("storage_identity") != self._storage_identity:
            return
        ids = data.get("ignored", [])
        if isinstance(ids, list):
            self._ignored = {i for i in ids if isinstance(i, str)}
        raw_records = data.get("records", {})
        if isinstance(raw_records, dict):
            self._records = {
                key: value for key, value in raw_records.items()
                if isinstance(key, str) and isinstance(value, dict)
                and value.get("entity_id") == key
            }
        scanned = data.get("last_scan")
        self._last_scan = scanned if isinstance(scanned, str) else None
        self.sync_issue()

    async def _async_save(self) -> None:
        async with self._store_lock:
            await self._store.async_save({
            "storage_identity": self._storage_identity,
            "ignored": sorted(self._ignored),
            "records": self._records,
                "last_scan": self._last_scan,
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
                "last_scan": _format_time(self._last_scan),
            },
            data={"entry_id": self.entry.entry_id, "repair_type": "orphanic"},
        )

    def request_scan(self) -> bool:
        """Queue a background scan; repeated presses cannot overlap scans."""
        if self._scan_task and not self._scan_task.done():
            return False
        self._last_error = None
        self._scan_task = self.entry.async_create_background_task(
            self.hass, self._async_scan(), "Orphanic inventory scan"
        )
        return True

    async def _async_scan(self) -> None:
        """Only a completed query may replace the previous confirmed result."""
        try:
            inventory = await self.hass.async_add_executor_job(
                self._backend.list_physical_history
            )
            # Compare to the *current* Registry, after the database query.
            registry = er.async_get(self.hass)
            current_ids = set(registry.entities)
            new_orphans = {
                entity_id: record for entity_id, record in inventory.items()
                if entity_id not in current_ids
            }
            # Persist atomically before publishing the new scan result.
            previous, previous_scan = self._records, self._last_scan
            self._records = new_orphans
            self._last_scan = datetime.now(UTC).isoformat()
            try:
                await self._async_save()
            except Exception:
                self._records, self._last_scan = previous, previous_scan
                raise
            self.sync_issue()
            _LOGGER.info(
                "Orphanic scan complete: %s physical IDs, %s orphaned, %s ignored",
                len(inventory), len(new_orphans), self.ignored_count,
            )
        except Exception as err:  # noqa: BLE001 - never destroy a valid scan on failure
            self._last_error = str(err)
            _LOGGER.exception("Orphanic scan failed; previous results preserved")

    async def async_ignore(self, entity_ids: list[str]) -> bool:
        """Add currently detected orphan IDs to the independent ignore list."""
        selected = set(entity_ids)
        if not selected or not selected.issubset(set(self._records) - self._ignored):
            return False
        previous = set(self._ignored)
        self._ignored.update(selected)
        try:
            await self._async_save()
        except Exception:
            self._ignored = previous
            raise
        self.sync_issue()
        return True

    async def async_unignore(self, entity_ids: list[str]) -> bool:
        """Remove selected ignored IDs; a new scan can expose them again."""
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
        return True

    def remove_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, _ISSUE_ID)


class OrphanicRepairFlow(RepairsFlow):
    """Domain-based Repairs flow using Migrator-style form and confirmation."""

    def _manager(self) -> OrphanicManager | None:
        data = self.data or {}
        entry_id = data.get("entry_id")
        loaded = self.hass.data.get(DOMAIN, {}).get(entry_id, {})
        manager = loaded.get("orphanic")
        return manager if isinstance(manager, OrphanicManager) else None

    @staticmethod
    def _domain_counts(manager: OrphanicManager) -> Counter[str]:
        """Group current nonignored orphan IDs by their HA domain."""
        return Counter(
            record["entity_id"].split(".", 1)[0]
            for record in manager.active_records
        )

    def _available_ids(self, manager: OrphanicManager) -> list[str]:
        """Return the current domain's selectable orphan IDs."""
        domain = getattr(self, "_selected_domain", None)
        if not isinstance(domain, str):
            return []
        return [
            record["entity_id"]
            for record in manager.active_records
            if record["entity_id"].split(".", 1)[0] == domain
        ]

    def __getattr__(self, name: str) -> Any:
        """Route dynamic HA menu steps for arbitrary Entity Registry domains.

        Home Assistant menu options are step IDs. The active domains are only
        known after a scan; a separate static method per domain would exclude
        custom domains. FlowManager checks hasattr() then getattr() for each
        menu option, so a validated dynamic step can use the normal menu UI.
        """
        prefix = "async_step_domain_"
        if not name.startswith(prefix):
            raise AttributeError(name)

        domain = name.removeprefix(prefix)
        if not re.fullmatch(r"[a-z][a-z0-9_]*", domain):
            raise AttributeError(name)

        async def async_select_domain(
            user_input: dict[str, Any] | None = None,
        ) -> RepairsFlowResult:
            manager = self._manager()
            if manager is None:
                return self.async_abort(reason="integration_not_loaded")
            if domain not in self._domain_counts(manager):
                return await self.async_step_init()
            self._selected_domain = domain
            self._selected_ids: list[str] = []
            return await self.async_step_ignore_selected()

        return async_select_domain

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Primary dialog: one menu item per domain, ordered by orphan count."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        if manager.active_count == 0:
            return self.async_abort(reason="orphanic_no_items")

        counts = self._domain_counts(manager)
        options = {
            f"domain_{domain}": f"{domain} ({count})"
            for domain, count in sorted(
                counts.items(), key=lambda pair: (-pair[1], pair[0])
            )
        }
        options["recheck"] = "Recheck again"

        return self.async_show_menu(
            step_id="init",
            menu_options=options,
            description_placeholders={
                "count": str(manager.active_count),
                "domain_count": str(len(counts)),
                "last_scan": _format_time(manager.last_scan),
            },
        )

    async def async_step_recheck(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        manager.request_scan()
        return self.async_abort(reason="orphanic_scan_queued")

    async def async_step_ignore_selected(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Secondary dialog: select IDs, then review without ignoring yet."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        available = self._available_ids(manager)
        if not available:
            return await self.async_step_init()

        errors: dict[str, str] = {}
        selected_ids = getattr(self, "_selected_ids", [])
        if user_input is not None:
            selected = user_input.get("entity_ids", [])
            if (
                not isinstance(selected, list)
                or not selected
                or not set(selected).issubset(available)
            ):
                errors["entity_ids"] = "invalid_selection"
            else:
                # Keep the selection until confirmation (or Back) as in
                # Migrator's Rename historical data form.
                self._selected_ids = list(dict.fromkeys(selected))
                return await self.async_step_confirm_ignore()

        return self.async_show_form(
            step_id="ignore_selected",
            data_schema=vol.Schema({
                vol.Required(
                    "entity_ids", default=[item for item in selected_ids if item in available]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=available,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            }),
            errors=errors,
            description_placeholders={
                "domain": self._selected_domain,
                "count": str(len(available)),
            },
        )

    async def async_step_confirm_ignore(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Tertiary dialog: native Confirm / Back menu, no data writes yet."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        selected = getattr(self, "_selected_ids", [])
        if not selected or not set(selected).issubset(self._available_ids(manager)):
            self._selected_ids = []
            return await self.async_step_ignore_selected()

        return self.async_show_menu(
            step_id="confirm_ignore",
            menu_options=[
                "confirm_ignore_selected", "back_to_selection", "back_to_domains"
            ],
            description_placeholders={
                "domain": self._selected_domain,
                "selected_count": str(len(selected)),
            },
        )

    async def async_step_back_to_selection(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Return to the secondary form with the previous IDs preselected."""
        return await self.async_step_ignore_selected()

    async def async_step_back_to_domains(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Return to the primary domain menu without changing Ignore List."""
        self._selected_ids = []
        return await self.async_step_init()

    async def async_step_confirm_ignore_selected(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Persist an Ignore decision only after explicit confirmation."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")

        selected = getattr(self, "_selected_ids", [])
        if not selected or not set(selected).issubset(self._available_ids(manager)):
            self._selected_ids = []
            return await self.async_step_ignore_selected()

        try:
            if await manager.async_ignore(selected):
                return self.async_abort(reason="orphanic_ignore_saved")
            return self.async_abort(reason="stale_selection")
        except Exception:
            _LOGGER.exception("Failed to save Orphanic ignore list")
            return self.async_abort(reason="save_failed")
