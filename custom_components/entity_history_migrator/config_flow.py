"""Config flow for Entity History Migrator."""

from __future__ import annotations

import logging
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


from .entity_navigation import EntitySelectionFlow, PrefixLevel, entity_options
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


class EntityHistoryMigratorOptionsFlow(EntitySelectionFlow, config_entries.OptionsFlow):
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
        # A native read-only multiline selector keeps the connection values
        # together. Separate ConstantSelectors add a fixed gap per line.
        introduction = details[0] if details else ""
        connection_details = "\n".join((f"Database type: {backend_name}", *details[1:]))

        return self.async_show_form(
            step_id="settings",
            description_placeholders={"connection_introduction": introduction},
            data_schema=vol.Schema({
                vol.Required("general"): section(vol.Schema({
                    vol.Optional("connection_info", default=connection_details):
                        selector.TextSelector(selector.TextSelectorConfig(
                            multiline=True, read_only=True,
                        )),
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

    _nav_missing = "orphanic_not_loaded"
    _nav_stale = "orphanic_stale_selection"
    _nav_group_step = "ignored_select_group"
    _nav_actions = ("remove",)

    def _nav_ids(self, manager: OrphanicManager) -> list[str]:
        return manager.ignored_ids

    async def _nav_root(self) -> FlowResult:
        return await self.async_step_orphanic_ignored()

    async def async_step_orphanic_ignored(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="orphanic_not_loaded")
        options, counts = self._root_options(manager)
        if not counts:
            return self.async_show_menu(
                step_id="orphanic_empty",
                menu_options=["init"],
            )
        options["init"] = "← Back"
        return self.async_show_menu(
            step_id="orphanic_ignored",
            menu_options=options,
            description_placeholders={
                "count": str(len(manager.ignored_ids)),
                "domain_count": str(len(counts)),
            },
        )

    async def async_step_ignored_select_group(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._show_current()

    def _render_form(
        self, level: PrefixLevel, record_counts: dict[str, int],
        errors: dict[str, str] | None = None,
    ) -> FlowResult:
        self._prepare_leaf(level)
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
        return await self._submit_selection(user_input)

    async def _apply_selection(self, manager: OrphanicManager, action: str) -> FlowResult:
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
