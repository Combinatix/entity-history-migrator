"""Orphanic Repairs flows."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.helpers import selector

from ..const import DOMAIN
from ..entity_navigation import EntitySelectionFlow, PrefixLevel, entity_options
from ..helpers import format_timestamp
from .manager import OrphanicManager

_LOGGER = logging.getLogger(__package__)


class OrphanicRepairFlow(EntitySelectionFlow, RepairsFlow):
    """Browse orphaned Entity IDs with native menus and leaf-only checkboxes."""

    def _manager(self) -> OrphanicManager | None:
        data = self.data or {}
        entry_id = data.get("entry_id")
        loaded = self.hass.data.get(DOMAIN, {}).get(entry_id, {})
        manager = loaded.get("orphanic")
        return manager if isinstance(manager, OrphanicManager) else None

    _nav_missing = "integration_not_loaded"
    _nav_stale = "stale_selection"
    _nav_group_step = "select_group"
    _nav_actions = ("clear", "ignore", "delete")

    def _nav_ids(self, manager: OrphanicManager) -> list[str]:
        return [record["entity_id"] for record in manager.active_records]

    async def _nav_root(self) -> RepairsFlowResult:
        return await self.async_step_init()

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        if manager.active_count == 0:
            return self.async_abort(reason="orphanic_no_items")

        options, counts = self._root_options(manager)
        options["recheck"] = "Recheck again"
        return self.async_show_menu(
            step_id="init",
            menu_options=options,
            description_placeholders={
                "count": str(manager.active_count),
                "domain_count": str(len(counts)),
                "last_scan": format_timestamp(manager.last_scan),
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

    async def async_step_select_group(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        return await self._show_current()

    def _render_form(
        self, level: PrefixLevel, record_counts: dict[str, int],
        errors: dict[str, str] | None = None,
    ) -> RepairsFlowResult:
        self._prepare_leaf(level)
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
        return await self._submit_selection(user_input)

    async def _apply_selection(self, manager: OrphanicManager, action: str) -> RepairsFlowResult:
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
