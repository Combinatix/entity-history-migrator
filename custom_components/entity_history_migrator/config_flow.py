"""Config flow for Entity History Migrator."""

from __future__ import annotations

from collections import Counter
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.influxdb.const import CONF_BUCKET
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult, section
from homeassistant.helpers import selector

from .backends import describe_connection
from .backends.influxdb_flux import (
    CONF_INFLUXDB_ENTRY_ID,
    InfluxConnectionSettings,
    get_connection_settings,
    home_assistant_influxdb_entries,
    validate_connection_data,
)
from .const import (
    BACKEND_INFLUXDB_FLUX,
    CONF_BACKEND_CONFIG,
    CONF_BACKEND_TYPE,
    CONF_CREATE_DELETION_REPAIR,
    CONF_MIGRATION_DELAY,
    CONF_TRACE_LOG_ENABLED,
    DEFAULT_CREATE_DELETION_REPAIR,
    DEFAULT_MIGRATION_DELAY,
    DEFAULT_TRACE_LOG_ENABLED,
    DOMAIN,
)


from .entity_navigation import EntityPrefixNavigator, PrefixLevel, entity_options
from .orphanic.manager import OrphanicManager


def _connection_summary(settings: InfluxConnectionSettings | None) -> str:
    """Describe the inherited connection without exposing the token."""
    if settings is None:
        return "No linked Home Assistant InfluxDB v2 connection is available."
    return (
        f"URL: {settings['url']}\n"
        f"Organization: {settings['organization']}\n"
        f"Bucket: {settings['bucket']}\n"
        f"Verify SSL: {'Yes' if settings['verify_ssl'] else 'No'}"
    )


def _settling_delay_schema():
    """Accept delays from zero seconds to one hour."""
    return vol.All(vol.Coerce(int), vol.Range(min=0, max=3600))


async def _async_validate_connection(
    hass: HomeAssistant,
    data: dict[str, Any],
) -> dict[str, str]:
    """Validate URL, authentication, organization and readable bucket.

    This is deliberately read-only and verifies that exactly one selected bucket
    is visible to the supplied InfluxDB v2 credentials.
    """
    bucket = data[CONF_BUCKET]

    def _test_connection() -> None:
        validate_connection_data(data)

    try:
        await hass.async_add_executor_job(_test_connection)
    except LookupError:
        return {"base": "invalid_bucket"}
    except ConnectionError as err:
        message = str(err).lower()
        if (
            "organization" in message
            or "could not find org" in message
            or "org not found" in message
        ) and "not found" in message:
            return {"base": "invalid_organization"}
        if "authorization" in message or "unauthorized" in message or "token" in message:
            return {"base": "invalid_auth"}
        return {"base": "cannot_connect"}
    except Exception as err:  # noqa: BLE001 - map library-specific validation errors
        message = str(err).lower()
        if (
            "organization" in message
            or "could not find org" in message
            or "org not found" in message
        ) and "not found" in message:
            return {"base": "invalid_organization"}
        if (
            "authorization" in message
            or "unauthorized" in message
            or "forbidden" in message
            or "token" in message
            or "401" in message
            or "403" in message
        ):
            return {"base": "invalid_auth"}
        return {"base": "unknown"}

    return {}


class EntityHistoryMigratorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up the migrator using the Home Assistant InfluxDB integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        connections = home_assistant_influxdb_entries(self.hass)
        if not connections:
            return self.async_abort(reason="no_influxdb_v2")
        if len(connections) > 1:
            return self.async_abort(reason="ambiguous_influxdb_v2")
        influx_entry = connections[0]

        errors = {}
        delay = DEFAULT_MIGRATION_DELAY
        if user_input is not None:
            delay = user_input[CONF_MIGRATION_DELAY]
            errors = await _async_validate_connection(self.hass, dict(influx_entry.data))
            if not errors:
                return self.async_create_entry(
                    title="Entity History Migrator",
                    data={
                        CONF_BACKEND_TYPE: BACKEND_INFLUXDB_FLUX,
                        CONF_BACKEND_CONFIG: {
                            CONF_INFLUXDB_ENTRY_ID: influx_entry.entry_id,
                        },
                    },
                    options={CONF_MIGRATION_DELAY: delay},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_MIGRATION_DELAY, default=delay): _settling_delay_schema()}
            ),
            errors=errors,
            description_placeholders={
                "current_connection": _connection_summary(
                    get_connection_settings(self.hass, influx_entry.entry_id)
                ),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> config_entries.OptionsFlow:
        return EntityHistoryMigratorOptionsFlow()


class EntityHistoryMigratorOptionsFlow(config_entries.OptionsFlow):
    """Edit worker and logging preferences."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Separate navigation from editable settings."""
        return self.async_show_menu(
            step_id="init", menu_options=["settings", "orphanic_ignored"],
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Edit shared and Migrator options in one sectioned form."""
        if user_input is not None:
            general = user_input["general"]
            migrator = user_input["migrator"]
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_TRACE_LOG_ENABLED: general[CONF_TRACE_LOG_ENABLED],
                    CONF_MIGRATION_DELAY: migrator[CONF_MIGRATION_DELAY],
                    CONF_CREATE_DELETION_REPAIR: migrator[CONF_CREATE_DELETION_REPAIR],
                }
            )

        options = self.config_entry.options
        backend_name, details = describe_connection(self.hass, self.config_entry)
        # Native ConstantSelectors render plain text, one field per line.
        connection_fields = {
            vol.Optional(f"connection_info_{index}", default=True):
                selector.ConstantSelector(selector.ConstantSelectorConfig(value=True, label=line))
            for index, line in enumerate((f"Database connection ({backend_name})", *details))
        }
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema({
                vol.Required("general"): section(vol.Schema({
                    **connection_fields,
                    vol.Required(
                        CONF_TRACE_LOG_ENABLED,
                        default=options.get(CONF_TRACE_LOG_ENABLED, DEFAULT_TRACE_LOG_ENABLED),
                    ): bool,
                }), {"collapsed": False}),
                vol.Required("migrator"): section(vol.Schema({
                    vol.Required(
                        CONF_MIGRATION_DELAY,
                        default=options.get(CONF_MIGRATION_DELAY, DEFAULT_MIGRATION_DELAY),
                    ): _settling_delay_schema(),
                    vol.Required(
                        CONF_CREATE_DELETION_REPAIR,
                        default=options.get(CONF_CREATE_DELETION_REPAIR, DEFAULT_CREATE_DELETION_REPAIR),
                    ): bool,
                }), {"collapsed": False}),
            }),
        )

    def _manager(self) -> OrphanicManager | None:
        loaded = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id, {})
        manager = loaded.get("orphanic")
        return manager if isinstance(manager, OrphanicManager) else None

    @staticmethod
    def _domain_counts(manager: OrphanicManager) -> Counter[str]:
        return Counter(entity_id.split(".", 1)[0] for entity_id in manager.ignored_ids)

    def _available_ids(self, manager: OrphanicManager) -> list[str]:
        domain = getattr(self, "_selected_domain", None)
        return [
            entity_id for entity_id in manager.ignored_ids
            if domain is None or entity_id.split(".", 1)[0] == domain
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
            ) -> FlowResult:
                manager = self._manager()
                if manager is None:
                    return self.async_abort(reason="orphanic_not_loaded")
                if domain not in self._domain_counts(manager):
                    return await self.async_step_orphanic_ignored()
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
            ) -> FlowResult:
                manager = self._manager()
                if manager is None:
                    return self.async_abort(reason="orphanic_not_loaded")
                level = self._navigator.level(self._available_ids(manager))
                if level != self._menu_level or prefix not in level.groups:
                    return self.async_abort(reason="orphanic_stale_selection")
                self._navigator.open_group(level, prefix)
                self._clear_selection()
                return await self._show_current()

            return async_select_group
        raise AttributeError(name)

    async def async_step_orphanic_ignored(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        self._clear_selection()
        counts = self._domain_counts(manager)
        if not counts:
            return self.async_show_menu(
                step_id="orphanic_empty",
                menu_options=["init"],
            )
        options = {
            f"domain_{domain}": f"{domain} ({count})"
            for domain, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        }
        self._selected_domain = None
        self._root_snapshot = tuple(sorted(set(manager.ignored_ids)))
        options["select_all"] = f"Select All ({len(self._root_snapshot)})"
        options["init"] = "← Back"
        return self.async_show_menu(
            step_id="orphanic_ignored",
            menu_options=options,
            description_placeholders={
                "count": str(len(manager.ignored_ids)),
                "domain_count": str(len(counts)),
            },
        )

    async def _show_current(self) -> FlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        available = self._available_ids(manager)
        level = self._navigator.level(available)
        while not level.count:
            self._clear_selection()
            if not self._navigator.back():
                return await self.async_step_orphanic_ignored()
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
            step_id="ignored_select_group",
            menu_options=options,
            description_placeholders={
                "scope": level.label,
                "count": str(level.count),
            },
        )

    async def async_step_ignored_select_group(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._show_current()

    async def async_step_individual_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        level = self._navigator.level(self._available_ids(manager))
        if level != self._menu_level or not level.groups or not level.individuals:
            return self.async_abort(reason="orphanic_stale_selection")
        self._navigator.open_individuals(level)
        self._clear_selection()
        return await self._show_current()

    async def async_step_select_all(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        if self._menu_level is not None:
            level = self._navigator.level(self._available_ids(manager))
            if level != self._menu_level or not level.groups:
                return self.async_abort(reason="orphanic_stale_selection")
            self._navigator.open_all(level)
        else:
            current = tuple(sorted(set(manager.ignored_ids)))
            if not self._root_snapshot or current != self._root_snapshot:
                return self.async_abort(reason="orphanic_stale_selection")
            self._selected_domain = None
            self._navigator = EntityPrefixNavigator(None)
        self._clear_selection()
        return await self._show_current()

    async def async_step_back_level(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        self._clear_selection()
        if not self._navigator.back():
            return await self.async_step_orphanic_ignored()
        return await self._show_current()

    def _render_form(
        self, level: PrefixLevel, record_counts: dict[str, int],
        errors: dict[str, str] | None = None,
    ) -> FlowResult:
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
        return self.async_show_form(
            step_id="ignored_select_entities",
            data_schema=vol.Schema({
                vol.Optional("entity_ids", default=self._selected_ids):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=entity_options(level.individuals, record_counts),
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                vol.Required("action", default="remove"):
                    selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {"value": "remove", "label": "Remove from Ignore List"},
                                {"value": "back", "label": "← Back"},
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
            }),
            errors=errors or {},
            description_placeholders={
                "scope": level.label,
                "count": str(level.count),
            },
        )

    async def async_step_ignored_select_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is None:
            return await self._show_current()
        # Back is navigation, not an operation; it accepts an empty selection.
        action = user_input.get("action")
        if action == "back":
            return await self.async_step_back_level()

        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        level = self._navigator.level(self._available_ids(manager))
        if level.groups or not level.count:
            return self.async_abort(reason="orphanic_stale_selection")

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
            return self.async_abort(reason="orphanic_stale_selection")
        if action != "remove":
            errors["action"] = "invalid_action"

        self._selected_ids = (
            sorted({item for item in selected
                    if isinstance(item, str) and item in self._leaf_snapshot
                    and item in level.individuals})
            if isinstance(selected, list) else []
        )
        if errors:
            return self._render_form(level, manager.record_counts, errors)

        # Submit is the sole approval for this reversible action.
        try:
            if await manager.async_unignore(self._selected_ids):
                if reason := manager.blocked_reason:
                    return self.async_abort(
                        reason="orphanic_ignore_updated_blocked",
                        description_placeholders={"reason": reason},
                    )
                return self.async_abort(reason="orphanic_ignore_updated")
            return self.async_abort(reason="orphanic_stale_selection")
        except Exception:
            logging.getLogger(__name__).exception("Failed to remove selected IDs from Orphanic ignore list")
            return self.async_abort(reason="orphanic_save_failed")

    async def async_step_orphanic_empty(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self.async_step_init()
