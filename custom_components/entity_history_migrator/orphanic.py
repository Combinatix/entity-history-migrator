"""Orphanic: backend-agnostic, read-only orphan inventory.

Orphanic compares history returned by the database backend against the live
Home Assistant Entity Registry and live State Machine. It never examines migration Timeline, Journal
or Ledger, and never implements backend-specific queries.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
import re
from collections import Counter
from collections.abc import Callable
from typing import Any, TYPE_CHECKING

from homeassistant import data_entry_flow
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
from .entity_navigation import EntityPrefixNavigator, PrefixLevel, entity_options

if TYPE_CHECKING:
    from .engine.worker import TraceLog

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
    ) -> None:
        self.hass = hass
        self.entry = entry
        self._backend = backend
        self._trace = trace
        self._scan_gate = scan_gate
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY)
        self._records: dict[str, dict[str, Any]] = {}
        self._ignored: set[str] = set()
        self._last_scan: str | None = None
        self._last_error: str | None = None
        self._last_request_blocked = False
        # All cache and Ignore List mutations share one lock through persistence.
        self._state_lock = asyncio.Lock()
        self._scan_generation = 0
        self._clear_pending = 0
        self._clear_dirty = False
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
        """Persist a snapshot while the caller owns _state_lock."""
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
                previous, previous_scan = self._records, self._last_scan
                self._records = new_orphans
                self._last_scan = datetime.now(UTC).isoformat()
                try:
                    await self._async_save()
                except Exception:
                    self._records, self._last_scan = previous, previous_scan
                    raise
                # Clear Scan can announce invalidation while the store is saving.
                # It will acquire the same lock and persist the empty result next.
                if generation != self._scan_generation:
                    await self._async_trace("SCAN DISCARDED reason=Clear Scan during save")
                    return
                self._clear_dirty = False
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
        # Announce invalidation before waiting for a scan commit to release the lock.
        self._scan_generation += 1
        self._clear_pending += 1
        try:
            async with self._state_lock:
                count = len(self._records)
                needs_save = bool(self._records or self._last_scan or self._clear_dirty)
                self._records = {}
                self._last_scan = None
                self._last_error = None
                self._last_request_blocked = False
                self._clear_dirty = needs_save
                # Invalidate the in-memory results even if persistence fails.
                self.sync_issue()
                if needs_save:
                    await self._async_save()
                    self._clear_dirty = False
            await self._async_trace(f"CLEAR SCAN source={source} count={count}")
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
            previous = self._records
            cleared = {key: value for key, value in previous.items() if key not in selected}
            self._records = cleared
            try:
                await self._async_save()
            except Exception:
                # A scan started after this action may already own the new cache.
                if self._records is cleared:
                    self._records = previous
                raise
            self.sync_issue()
        await self._async_trace(f"CLEAR RECORDS count={len(selected)} ids={','.join(sorted(selected))}")
        return True

    def remove_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, _ISSUE_ID)


class OrphanicRepairFlow(RepairsFlow):
    """Browse orphaned Entity IDs with native menus and leaf-only checkboxes."""

    def _manager(self) -> OrphanicManager | None:
        data = self.data or {}
        entry_id = data.get("entry_id")
        loaded = self.hass.data.get(DOMAIN, {}).get(entry_id, {})
        manager = loaded.get("orphanic")
        return manager if isinstance(manager, OrphanicManager) else None

    @staticmethod
    def _domain_counts(manager: OrphanicManager) -> Counter[str]:
        return Counter(
            record["entity_id"].split(".", 1)[0]
            for record in manager.active_records
        )

    def _available_ids(self, manager: OrphanicManager) -> list[str]:
        domain = getattr(self, "_selected_domain", None)
        return [
            record["entity_id"]
            for record in manager.active_records
            if domain is None or record["entity_id"].split(".", 1)[0] == domain
        ]

    def _clear_selection(self) -> None:
        self._selected_ids: list[str] | None = None
        self._leaf_snapshot: tuple[str, ...] = ()
        self._menu_level: PrefixLevel | None = None
        self._root_snapshot: tuple[str, ...] = ()
        self._group_options: dict[str, str] = {}

    def __getattr__(self, name: str) -> Any:
        """Route native dynamic menu steps without accepting unshown groups."""
        domain_prefix = "async_step_domain_"
        if name.startswith(domain_prefix):
            domain = name.removeprefix(domain_prefix)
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
                self._navigator = EntityPrefixNavigator(domain)
                self._clear_selection()
                return await self._show_current()

            return async_select_domain

        key = name.removeprefix("async_step_")
        options = self.__dict__.get("_group_options", {})
        if name.startswith("async_step_group_") and key in options:
            prefix = options[key]

            async def async_select_group(
                user_input: dict[str, Any] | None = None,
            ) -> RepairsFlowResult:
                manager = self._manager()
                if manager is None:
                    return self.async_abort(reason="integration_not_loaded")
                level = self._navigator.level(self._available_ids(manager))
                if level != self._menu_level or prefix not in level.groups:
                    return self.async_abort(reason="stale_selection")
                self._navigator.open_group(level, prefix)
                self._clear_selection()
                return await self._show_current()

            return async_select_group
        raise AttributeError(name)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        if manager.active_count == 0:
            return self.async_abort(reason="orphanic_no_items")

        self._clear_selection()
        counts = self._domain_counts(manager)
        options = {
            f"domain_{domain}": f"{domain} ({count})"
            for domain, count in sorted(
                counts.items(), key=lambda pair: (-pair[1], pair[0])
            )
        }
        self._selected_domain = None
        self._root_snapshot = tuple(sorted(set([record["entity_id"] for record in manager.active_records])))
        options["select_all"] = f"Select All ({len(self._root_snapshot)})"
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
        if manager.request_scan():
            return self.async_abort(reason="orphanic_scan_queued")
        if reason := manager.blocked_reason:
            return self.async_abort(reason="orphanic_scan_blocked", description_placeholders={"reason": reason})
        return self.async_abort(reason="orphanic_scan_running")

    async def _show_current(self) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        available = self._available_ids(manager)
        level = self._navigator.level(available)
        while not level.count:
            self._clear_selection()
            if not self._navigator.back():
                return await self.async_step_init()
            level = self._navigator.level(available)

        if not level.groups:
            return self._render_form(level, manager.record_counts)

        self._clear_selection()
        self._menu_level = level
        self._group_options = {
            f"group_{index}": prefix
            for index, prefix in enumerate(level.groups)
        }
        options = {
            key: f"{prefix} ({len(level.groups[prefix])})"
            for key, prefix in self._group_options.items()
        }
        if level.individuals:
            options["individual_entities"] = f"Individual entities ({len(level.individuals)})"
        options["select_all"] = f"Select All ({level.count})"
        options["back_level"] = "← Back"
        return self.async_show_menu(
            step_id="select_group",
            menu_options=options,
            description_placeholders={
                "scope": level.label,
                "count": str(level.count),
            },
        )

    async def async_step_select_group(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        return await self._show_current()

    async def async_step_individual_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        level = self._navigator.level(self._available_ids(manager))
        if level != self._menu_level or not level.groups or not level.individuals:
            return self.async_abort(reason="stale_selection")
        self._navigator.open_individuals(level)
        self._clear_selection()
        return await self._show_current()

    async def async_step_select_all(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        if self._menu_level is not None:
            level = self._navigator.level(self._available_ids(manager))
            if level != self._menu_level or not level.groups:
                return self.async_abort(reason="stale_selection")
            self._navigator.open_all(level)
        else:
            current = tuple(sorted(set([record["entity_id"] for record in manager.active_records])))
            if not self._root_snapshot or current != self._root_snapshot:
                return self.async_abort(reason="stale_selection")
            self._selected_domain = None
            self._navigator = EntityPrefixNavigator(None)
        self._clear_selection()
        return await self._show_current()

    async def async_step_back_level(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        self._clear_selection()
        if not self._navigator.back():
            return await self.async_step_init()
        return await self._show_current()

    def _render_form(
        self, level: PrefixLevel, record_counts: dict[str, int],
        errors: dict[str, str] | None = None,
    ) -> RepairsFlowResult:
        self._menu_level = None
        self._root_snapshot = ()
        self._group_options = {}
        self._leaf_snapshot = level.individuals
        # A new leaf starts fully selected; an explicitly empty selection is
        # distinct from a new leaf. Never select newly added IDs on Back.
        self._selected_ids = (
            list(level.individuals) if self._selected_ids is None else
            [item for item in self._selected_ids if item in level.individuals]
        )
        # Conditional form fields were introduced in HA 2026.11. Feature
        # detection keeps the older native form working without frontend hacks.
        warning_field = {}
        delete_label = "⚠ Delete history of selected entities from DB"
        try:
            marker = data_entry_flow.Optional(
                "delete_warning",
                default=True,
                visible={"field": "action", "value": "delete"},
            )
            warning_field[marker] = selector.ConstantSelector(
                selector.ConstantSelectorConfig(
                    value=True,
                    label="⚠️ All historical data for the selected entities will be permanently deleted.",
                )
            )
            delete_label = "Delete history of selected entities from DB"
        except (AttributeError, TypeError):
            pass

        return self.async_show_form(
            step_id="ignore_selected",
            data_schema=vol.Schema({
                vol.Optional("entity_ids", default=self._selected_ids):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=entity_options(level.individuals, record_counts),
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                vol.Required("action", default="clear"):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": "clear", "label": "Clear selected until next scan"},
                                {"value": "ignore", "label": "Add to Ignore List"},
                                {"value": "delete", "label": delete_label},
                                {"value": "back", "label": "← Back"},
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                **warning_field,
            }),
            errors=errors or {},
            description_placeholders={
                "scope": level.label,
                "count": str(level.count),
            },
        )

    async def async_step_ignore_selected(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        if user_input is None:
            return await self._show_current()
        # Back is navigation, not an operation; it accepts an empty selection.
        action = user_input.get("action")
        if action == "back":
            return await self.async_step_back_level()

        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        level = self._navigator.level(self._available_ids(manager))
        if level.groups or not level.count:
            return self.async_abort(reason="stale_selection")

        selected = user_input.get("entity_ids", [])
        errors: dict[str, str] = {}
        if (
            not isinstance(selected, list)
            or not selected
            or not all(isinstance(item, str) for item in selected)
        ):
            errors["entity_ids"] = "invalid_selection"
        elif (
            not set(selected).issubset(self._leaf_snapshot)
            or not set(selected).issubset(level.individuals)
        ):
            return self.async_abort(reason="stale_selection")
        if action not in ("clear", "ignore", "delete"):
            errors["action"] = "invalid_action"

        self._selected_ids = (
            sorted({item for item in selected
                    if isinstance(item, str) and item in self._leaf_snapshot
                    and item in level.individuals})
            if isinstance(selected, list) else []
        )
        if errors:
            return self._render_form(level, manager.record_counts, errors)

        if action == "clear":
            if manager.scan_status == "scanning":
                return self.async_abort(reason="orphanic_scan_running")
            try:
                if await manager.async_clear_records(self._selected_ids):
                    return self.async_abort(reason="orphanic_records_cleared")
                return self.async_abort(reason="stale_selection")
            except Exception:
                _LOGGER.exception("Failed to clear selected Orphanic scan records")
                return self.async_abort(reason="orphanic_clear_failed")

        if action == "delete":
            return self.async_abort(reason="delete_unavailable")

        # Submit is the sole approval for this reversible action.
        try:
            if await manager.async_ignore(self._selected_ids):
                return self.async_abort(reason="orphanic_ignore_saved")
            return self.async_abort(reason="stale_selection")
        except Exception:
            _LOGGER.exception("Failed to save Orphanic ignore list")
            return self.async_abort(reason="save_failed")
