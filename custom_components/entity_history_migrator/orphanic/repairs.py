"""Orphanic Repairs flows."""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.helpers import selector

from ..const import DOMAIN
from ..entity_navigation import EntityPrefixNavigator, PrefixLevel, entity_options
from ..helpers import format_timestamp
from .manager import OrphanicManager

_LOGGER = logging.getLogger(__package__)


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
