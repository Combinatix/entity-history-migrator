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


def _selection_rows(entity_ids: list[str]) -> dict[str, list[str]]:
    """Build disjoint prefix groups first, followed by ungrouped Entity IDs.

    Use the first underscore-delimited token as a bucket, then extend to the
    longest shared complete token prefix. Never group partial words or invent
    an Other group. Group keys cannot collide with actual HA Entity IDs.
    """
    buckets: dict[str, list[str]] = {}
    singles: list[str] = []
    for entity_id in sorted(set(entity_ids)):
        domain, _, object_id = entity_id.partition(".")
        first, sep, _ = object_id.partition("_")
        if not sep or not first:
            singles.append(entity_id)
            continue
        buckets.setdefault(f"{domain}.{first}_", []).append(entity_id)

    groups: dict[str, list[str]] = {}
    for prefix, members in buckets.items():
        if len(members) < 2:
            singles.extend(members)
            continue
        parts = [member[len(prefix):].split("_") for member in members]
        while all(len(part) > 1 for part in parts):
            token = parts[0][0]
            if not token or any(part[0] != token for part in parts):
                break
            prefix += token + "_"
            parts = [part[1:] for part in parts]
        groups[f"group:{prefix}"] = members

    return {
        **dict(sorted(groups.items())),
        **{entity_id: [entity_id] for entity_id in sorted(singles)},
    }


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
            self._selected_rows = []
            self._selection_snapshot = {}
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
        """Select disjoint groups or individual IDs, then review before saving."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        available = self._available_ids(manager)
        if not available:
            return await self.async_step_init()

        rows = _selection_rows(available)
        previous_rows = getattr(self, "_selection_snapshot", {})
        selected = getattr(self, "_selected_rows", [])
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = user_input.get("entity_ids", [])
            action = user_input.get("action")
            if (
                not isinstance(selected, list)
                or not selected
                or not all(isinstance(item, str) for item in selected)
            ):
                errors["entity_ids"] = "invalid_selection"
            elif any(
                key not in rows or previous_rows.get(key) != rows[key]
                for key in selected
            ):
                errors["base"] = "stale_selection"
            if action != "ignore":
                errors["action"] = "invalid_action"

            if not errors:
                self._selected_rows = list(dict.fromkeys(selected))
                self._pending_ids = sorted({
                    entity_id
                    for key in self._selected_rows
                    for entity_id in rows[key]
                })
                self._selection_snapshot = rows
                return await self.async_step_review_ignore()

        # Preserve only rows whose membership is unchanged. Never silently
        # include a newly discovered orphan in a previously selected group.
        default_selected = [
            key for key in selected
            if isinstance(key, str) and key in rows
            and previous_rows.get(key) == rows[key]
        ] if isinstance(selected, list) else []
        self._selected_rows = default_selected
        self._selection_snapshot = rows
        options = [
            {
                "value": key,
                "label": (
                    f"{key.removeprefix('group:')} ({len(members)})"
                    if key.startswith("group:") else key
                ),
            }
            for key, members in rows.items()
        ]
        return self.async_show_form(
            step_id="ignore_selected",
            data_schema=vol.Schema({
                vol.Required("entity_ids", default=default_selected):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                vol.Required("action", default="ignore"):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": "ignore", "label": "Ignore selected"}
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
            }),
            errors=errors,
            description_placeholders={
                "domain": self._selected_domain,
                "count": str(len(available)),
            },
        )

    async def async_step_review_ignore(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Display the exact expanded IDs; Submit alone does not save."""
        pending = getattr(self, "_pending_ids", [])
        if not pending:
            return await self.async_step_ignore_selected()
        return self.async_show_menu(
            step_id="review_ignore",
            menu_options=["confirm_ignore", "back_to_selection", "back_to_domains"],
            description_placeholders={
                "count": str(len(pending)),
                "entity_ids": "\n".join(f"- `{entity_id}`" for entity_id in pending),
            },
        )

    async def async_step_back_to_selection(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        return await self.async_step_ignore_selected()

    async def async_step_back_to_domains(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        self._selected_rows = []
        self._pending_ids = []
        self._selection_snapshot = {}
        return await self.async_step_init()

    async def async_step_confirm_ignore(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        """Only explicit Confirm may persist the reviewed physical IDs."""
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        pending = getattr(self, "_pending_ids", [])
        if not pending or not set(pending).issubset(self._available_ids(manager)):
            return self.async_abort(reason="stale_selection")
        try:
            if await manager.async_ignore(pending):
                return self.async_abort(reason="orphanic_ignore_saved")
            return self.async_abort(reason="stale_selection")
        except Exception:
            _LOGGER.exception("Failed to save Orphanic ignore list")
            return self.async_abort(reason="save_failed")
