"""Temporary administrator Action for the pre-0.9.2 ownership cutover."""

from __future__ import annotations

import asyncio
import logging

import voluptuous as vol

from homeassistant.core import ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util

from .backends import create_backend
from .backends.influxdb_flux import InfluxDBFluxBackend
from .backends.ledger_archive import SOURCE, prepare_archive, copy_archive, finish_archive
from .const import DOMAIN
from .helpers import async_history_operation, async_run_write

_LOGGER = logging.getLogger(__name__)
SERVICE = "archive_ledger"
SCHEMA = vol.Schema({
    vol.Optional("dry_run", default=True): bool,
    vol.Optional("confirm", default=False): bool,
})


def async_register_archive_action(hass, entry, backend, timeline, trace, gate, stop_admission):
    """Use the existing lock and idle gate; no automatic archival or reset."""
    active = None
    closing = False

    def check_idle():
        if closing or timeline.monitoring_closing:
            raise HomeAssistantError("EHM is closing; do not restart the old engine after archival")
        if not isinstance(backend, InfluxDBFluxBackend):
            raise HomeAssistantError("Ledger archive requires the InfluxDB v2 backend")
        current = create_backend(hass, entry)
        if current is None or current.storage_identity != backend.storage_identity:
            raise HomeAssistantError("Linked storage changed")
        if (reason := gate()) is not None:
            raise HomeAssistantError(reason)

    async def execute(call: ServiceCall) -> ServiceResponse:
        if not call.data["dry_run"] and not call.data["confirm"]:
            raise HomeAssistantError("Confirm that a verified backup exists and archival is intended")
        check_idle()
        lock = hass.data.get(f"{DOMAIN}.history_lock")
        if lock is not None and lock.locked():
            raise HomeAssistantError("A history operation is active; retry when idle")
        async with async_history_operation(hass, trace, "source=Admin action=archive_ledger"):
            check_idle()
            plan = await hass.async_add_executor_job(
                prepare_archive, backend, dt_util.now().strftime("%Y_%m_%d"),
            )
            check_idle()
            result = {
                "source": SOURCE, "archive": plan.destination,
                "bucket": backend.target_name, "records": len(plan.points),
            }
            if call.data["dry_run"]:
                return {**result, "status": "preview", "source_unchanged": True}
            if not plan.points:
                return {**result, "status": "empty", "source_unchanged": True}
            await trace.async_write(f"LEDGER ARCHIVE START destination={plan.destination} records={len(plan.points)}")
            await async_run_write(hass, copy_archive, backend, plan)
            check_idle()
            # No await between the final admission check and listener detachment.
            # Worker remains running but will no longer admit jobs. This also
            # prevents rebuilding the active Ledger before the operator unloads.
            stop_admission()
            try:
                await async_run_write(hass, finish_archive, backend, plan)
            except Exception:
                _LOGGER.exception("Ledger archive finalization failed; retain backup and do not reload EHM")
                raise
            await trace.async_write(f"LEDGER ARCHIVE DONE destination={plan.destination} records={len(plan.points)}")
            return {**result, "status": "archived", "source_empty": True,
                    "next": "Disable EHM now. Do not reload or restart this build with the old metadata."}

    async def handle(call: ServiceCall) -> ServiceResponse:
        nonlocal active
        if closing or active is not None:
            raise HomeAssistantError("Ledger archive is busy or unloading")
        active = asyncio.create_task(execute(call))
        try:
            return await active
        except HomeAssistantError:
            raise
        except Exception as err:
            _LOGGER.exception("Ledger archive failed")
            raise HomeAssistantError(
                "Ledger archive failed. Review the log and retain the backup. "
                "If finalization started, do not reload until resolved."
            ) from err
        finally:
            active = None

    async_register_admin_service(
        hass, DOMAIN, SERVICE, handle, schema=SCHEMA, supports_response=SupportsResponse.OPTIONAL,
    )

    async def unregister():
        nonlocal closing
        closing = True
        hass.services.async_remove(DOMAIN, SERVICE)
        if active is not None:
            await asyncio.gather(active, return_exceptions=True)

    return unregister
