"""Entity History Migrator."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.instance_id import async_get as async_get_instance_id

from .backends import create_backend
from .backends.influxdb_flux import CONF_INFLUXDB_ENTRY_ID
from .const import (
    CONF_BACKEND_CONFIG,
    CONF_CREATE_DELETION_REPAIR,
    CONF_MIGRATION_DELAY,
    CONF_TRACE_LOG_ENABLED,
    DEFAULT_CREATE_DELETION_REPAIR,
    DEFAULT_MIGRATION_DELAY,
    DEFAULT_TRACE_LOG_ENABLED,
    DOMAIN,
    MONITORING_HEARTBEAT_SECONDS,
    PLATFORMS,
    VERSION,
)
from .helpers import async_history_operation, async_run_write
from .diagnostics_tests import async_register_diagnostics
from .migrator.journal import ProcessingJournal
from .migrator.ledger import (
    completed_deletion_ids,
    ensure_deletion_history_ledger,
    has_deletion_decision,
)
from .migrator.timeline import EntityTimeline
from .migrator.monitoring import MonitoringCoverage
from .trace import TraceLog
from .storage_reset import async_storage_preflight
from .worker import async_worker
from .orphanic.manager import OrphanicManager
from .migrator.status import blocking_reason
from .migrator.repairs import (
    async_close_restored_deletion,
    async_create_deletion_issue,
    async_remove_conflict_issues,
    async_remove_stale_migrator_issues,
    async_remove_deletion_issue,
    async_sync_conflict_issues,
)

_LOGGER = logging.getLogger(__name__)


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when integration options or backend settings change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _registry_change_affects_orphanic(data: dict[str, Any]) -> bool:
    """Only Entity ID lifecycle changes invalidate the physical inventory."""
    entity_id = data.get("entity_id")
    if not isinstance(entity_id, str) or not entity_id:
        return False
    action = data.get("action")
    if action in ("create", "remove"):
        return True
    previous = data.get("old_entity_id")
    return (
        action == "update"
        and isinstance(previous, str)
        and bool(previous)
        and previous != entity_id
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Entity History Migrator."""
    started = monotonic()
    trace = TraceLog(
        hass,
        write_file=bool(
            entry.options.get(CONF_TRACE_LOG_ENABLED, DEFAULT_TRACE_LOG_ENABLED)
        ),
    )
    await trace.async_write("_" * 78, module="EHM")
    await trace.async_write(f"*** SETUP START *** version={VERSION}", module="EHM")
    backend = create_backend(hass, entry, ha_instance_id=await async_get_instance_id(hass))
    if backend is None:
        raise ConfigEntryNotReady(
            "The existing history target does not match an available linked "
            "Home Assistant InfluxDB v2 connection"
        )

    # Keep the existing link and options. Drop any saved debug connection data.
    saved_backend = entry.data[CONF_BACKEND_CONFIG]
    inherited_config = {CONF_INFLUXDB_ENTRY_ID: saved_backend[CONF_INFLUXDB_ENTRY_ID]}
    if saved_backend != inherited_config:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_BACKEND_CONFIG: inherited_config}
        )

    # Validate raw schema versions before HA Store can try loading/migrating them.
    try:
        compatible = await async_storage_preflight(hass, entry, backend)
    except Exception as err:  # noqa: BLE001
        raise ConfigEntryNotReady("Cannot inspect EHM storage schemas") from err
    if not compatible:
        return False

    timeline = EntityTimeline(hass)
    await timeline.async_load()
    monitoring = MonitoringCoverage(hass, timeline)
    journal = ProcessingJournal(hass)
    await journal.async_load()
    fresh = not timeline.entries() and not timeline.monitoring_events()
    if fresh and (journal.has_processing_state() or await monitoring.has_saved_state()):
        raise ConfigEntryNotReady("Incomplete EHM clean start: Journal or Monitoring exists without Timeline")
    # Bind this backend to the HA instance before admitting any lifecycle work.
    # A missing marker with existing local facts is a setup failure, not a reset.
    try:
        async with async_history_operation(hass, trace, "source=Startup action=initialize_ledger"):
            initialized = await async_run_write(hass, backend.initialize_ledger, fresh)
    except Exception as err:  # noqa: BLE001
        await trace.async_write(f"LEDGER INITIALIZATION FAILED error={type(err).__name__}")
        raise ConfigEntryNotReady("Cannot initialize or verify the instance Ledger") from err
    await trace.async_write(f"LEDGER '{backend.ledger_measurement}' {'INITIALIZED' if initialized else 'VERIFIED'}")
    if fresh:
        async_remove_stale_migrator_issues(hass)
    await journal.async_reconcile(timeline)
    recovered = await monitoring.async_recover(datetime.now(UTC).isoformat())
    if recovered is not None:
        await trace.async_write(f"MONITORING RECOVERED stop={recovered}")

    migration_delay = entry.options.get(
        CONF_MIGRATION_DELAY,
        DEFAULT_MIGRATION_DELAY,
    )
    create_deletion_repair = entry.options.get(
        CONF_CREATE_DELETION_REPAIR,
        DEFAULT_CREATE_DELETION_REPAIR,
    )
    entity_registry = er.async_get(hass)
    registry_changes_in_progress = 0
    orphanic_manager: OrphanicManager | None = None

    # Capture event-time entry snapshots while startup awaits store/DB work.
    # No direct access to HA's internal files or deleted-entity retention.
    pending_registry_events: list[tuple[Event, Any]] = []
    registry_dispatch_ready = False
    registry_listener_closed = False
    registry_drain_task: asyncio.Task | None = None
    heartbeat_task: asyncio.Task | None = None
    monitoring_stopped_at: str | None = None

    @callback
    def _capture_registry_event(event: Event[dict[str, Any]]) -> None:
        nonlocal registry_changes_in_progress, registry_drain_task
        if registry_listener_closed or not timeline.monitoring_healthy:
            return
        if not _registry_change_affects_orphanic(event.data):
            return
        entity_id = event.data.get("entity_id")
        snapshot = entity_registry.async_get(entity_id) if isinstance(entity_id, str) else None
        pending_registry_events.append((event, snapshot))
        registry_changes_in_progress += 1
        if registry_dispatch_ready and (registry_drain_task is None or registry_drain_task.done()):
            registry_drain_task = entry.async_create_task(
                hass, _async_drain_registry_events(),
                "Record Entity Registry lifecycle changes", eager_start=False,
            )

    remove_registry_listener = hass.bus.async_listen(
        er.EVENT_ENTITY_REGISTRY_UPDATED, _capture_registry_event,
    )

    @callback
    def unsubscribe_registry() -> None:
        nonlocal registry_listener_closed, monitoring_stopped_at
        if not registry_listener_closed:
            registry_listener_closed = True
            timeline.monitoring_closing = True
            remove_registry_listener()
            monitoring_stopped_at = datetime.now(UTC).isoformat()

    entry.async_on_unload(unsubscribe_registry)
    active_entries = tuple(entity_registry.entities.values())
    active_ids = {item.id for item in active_entries}
    setup_timestamp = datetime.now(UTC).isoformat()

    # Only the first observation of an otherwise unknown identity is a baseline.
    # A single batch save avoids one disk write per pre-existing entity.
    baselines = await timeline.async_append_baselines(
        tuple((item.id, item.entity_id) for item in active_entries), setup_timestamp,
    )
    if baselines:
        await trace.async_write(f"REGISTRY BASELINE count={baselines} timestamp={setup_timestamp}")

    # Reconcile the current registry snapshot, not mutable deleted-entry storage.
    # Observation times are conservative boundaries, not exact event times.
    for registry_entry in active_entries:
        latest = timeline.latest_event(registry_entry.id)
        if latest is None:
            continue
        if latest["event_type"] == "delete":
            restored = await timeline.async_append_restore(
                registry_entry.id, registry_entry.entity_id, setup_timestamp,
                boundary_estimated=True,
            )
            if restored is not None:
                await trace.async_write(
                    "REGISTRY RESTORE RECONCILED "
                    f"registry={registry_entry.id} entity={registry_entry.entity_id} "
                    f"timestamp={setup_timestamp} boundary=estimated"
                )
            continue
        if latest["entity_id"] != registry_entry.entity_id:
            reconciled_rename = await timeline.async_append_rename(
                registry_entry.id, latest["entity_id"], registry_entry.entity_id,
                setup_timestamp,
                boundary_estimated=True,
            )
            await journal.async_register_rename_revision(reconciled_rename)
            await trace.async_write(
                "REGISTRY RENAME RECONCILED "
                f"registry={registry_entry.id} old={latest['entity_id']} "
                f"new={registry_entry.entity_id} timestamp={setup_timestamp} boundary=estimated"
            )

    # Previously observed active identities that are no longer in the registry
    # are known to be absent, but their exact deletion times are not known.
    for registry_id, events in timeline.grouped().items():
        latest = events[-1]
        if registry_id in active_ids or latest["event_type"] == "delete":
            continue
        reconciled_delete = await timeline.async_append_delete(
            registry_id, latest["entity_id"], setup_timestamp,
            boundary_estimated=True,
        )
        await journal.async_close_registry_entry(registry_id)
        await trace.async_write(
            "REGISTRY DELETE RECONCILED "
            f"registry={registry_id} entity={latest['entity_id']} "
            f"event={reconciled_delete['id']} timestamp={setup_timestamp} boundary=estimated"
        )

    # The event payload for remove contains only entity_id. This small cache is
    # therefore an event-time lookup from the authoritative Registry, not a
    # second persistent source of current entity state.
    registry_identity: dict[str, str] = {
        registry_entry.entity_id: registry_entry.id for registry_entry in active_entries
    }

    session_id = await monitoring.async_start(setup_timestamp)
    await trace.async_write(f"MONITORING START session={session_id} timestamp={setup_timestamp}")

    async def _async_resolve_restoration(deletion: dict[str, Any]) -> bool:
        """Apply the same restoration policy at startup and for live events."""
        if not await async_close_restored_deletion(hass, journal, timeline, backend, deletion):
            return False
        restored = timeline.restoration_for_deletion(deletion)
        try:
            await trace.async_write(
                f"ENTITY RESTORATION registry={deletion['registry_entry_id']} "
                f"delete_event={deletion['id']} restore_event={restored['id']} "
                "deletion_repair=closed"
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Could not write Entity Restoration trace")
        return True

    # Read positive completion evidence once per registry identity at startup.
    # Incomplete decisions, missing metadata and failed reads retain recovery.
    completed_by_registry: dict[str, set[str]] = {}
    for deletion_event in timeline.deletion_events():
        request = journal.deletion_request(
            backend.storage_identity, str(deletion_event["id"])
        )
        if (
            request is not None
            and request["decision"] == "delete"
            and request["status"] == "queued"
        ):
            async_remove_deletion_issue(hass, deletion_event)
            continue
        if not create_deletion_repair:
            async_remove_deletion_issue(hass, deletion_event)
        restored_closed = False
        try:
            async with async_history_operation(
                hass, trace, f"source=Startup action=deletion_metadata event={deletion_event['id']}"
            ):
                registry_id = str(deletion_event["registry_entry_id"])
                event_id = str(deletion_event["id"])
                if request is None:
                    if registry_id not in completed_by_registry:
                        try:
                            entries = await hass.async_add_executor_job(
                                backend.list_ledger_entries, registry_id
                            )
                        except Exception:  # noqa: BLE001
                            # No positive proof: use the original recovery path.
                            _LOGGER.debug("Could not read startup completion evidence", exc_info=True)
                            completed_by_registry[registry_id] = set()
                        else:
                            completed_by_registry[registry_id] = completed_deletion_ids(entries)
                    if event_id in completed_by_registry[registry_id]:
                        async_remove_deletion_issue(hass, deletion_event)
                        continue
                restored_closed = await _async_resolve_restoration(deletion_event)
                lifecycle_events = timeline.lifecycle_events_through(
                    registry_id,
                    str(deletion_event["id"]),
                )
                summary = await async_run_write(
                    hass, ensure_deletion_history_ledger, backend, deletion_event,
                    lifecycle_events, journal.entries(),
                )
            if create_deletion_repair and not restored_closed:
                resolved = await hass.async_add_executor_job(
                    has_deletion_decision, backend, deletion_event
                )
                if resolved:
                    async_remove_deletion_issue(hass, deletion_event)
                else:
                    async_create_deletion_issue(
                        hass, entry, deletion_event, summary
                    )
        except Exception:  # noqa: BLE001
            _LOGGER.warning(
                "Could not reconcile deletion metadata or Repair for %s; it "
                "will be retried on the next integration restart",
                deletion_event.get("entity_id", "unknown"),
                exc_info=True,
            )
            if create_deletion_repair and not restored_closed:
                async_create_deletion_issue(hass, entry, deletion_event)

    async def _async_record_registry_change(event: Event[dict[str, Any]], registry_entry) -> None:
        """Record Entity Registry lifecycle changes relevant to ownership."""
        data = event.data
        action = data.get("action")
        current_entity_id = data.get("entity_id")

        if not isinstance(current_entity_id, str) or not current_entity_id:
            return

        if action == "create":
            if registry_entry is None:
                raise RuntimeError("Create event has no Registry Entry snapshot")
            timestamp = event.time_fired.isoformat()
            latest = timeline.latest_event(registry_entry.id)
            if latest is not None and latest["event_type"] != "delete" and latest["entity_id"] != current_entity_id:
                raise RuntimeError("Create event conflicts with the last known alias")
            registry_identity[current_entity_id] = registry_entry.id
            recorded = await timeline.async_record_creation(
                registry_entry.id, current_entity_id, timestamp,
            )
            if recorded is not None:
                await trace.async_write(
                    f"REGISTRY {recorded['event_type'].upper()} "
                    f"registry={registry_entry.id} entity={current_entity_id} "
                    f"event={recorded['id']} timestamp={timestamp}"
                )
                if recorded["event_type"] == "restore":
                    lifecycle = timeline.lifecycle_events_through(
                        registry_entry.id, recorded["id"],
                    )
                    latest = lifecycle[-2]
                    await _async_resolve_restoration(latest)
            return

        if action == "remove":
            registry_entry_id = registry_identity.pop(current_entity_id, None)
            if registry_entry_id is None:
                raise RuntimeError(f"Deletion {current_entity_id} has no cached Registry ID")
            event_timestamp = event.time_fired.isoformat()
            latest = timeline.latest_event(registry_entry_id)
            if latest is None or latest["event_type"] == "delete" or latest["entity_id"] != current_entity_id:
                raise RuntimeError("Deletion event does not match the last known alias")
            timeline_event = await timeline.async_append_delete(
                registry_entry_id,
                current_entity_id,
                event_timestamp,
            )
            await trace.async_write(
                "REGISTRY DELETE "
                f"registry={registry_entry_id} entity={current_entity_id} "
                f"event={timeline_event['id']} timestamp={event_timestamp}"
            )

            # A deleted entity cannot remain an active migration target. Keep
            # completed audit rows intact, but close pending/conflict work.
            await journal.async_close_registry_entry(registry_entry_id)
            async_sync_conflict_issues(hass, entry, journal, timeline)

            deletion_summary = None
            try:
                async with async_history_operation(
                    hass, trace,
                    f"source=Registry action=deletion_metadata event={timeline_event['id']}",
                ):
                    # A callback waiting across reload must not write through an old backend.
                    if hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("journal") is not journal:
                        return
                    lifecycle_events = timeline.lifecycle_events_through(
                        registry_entry_id, timeline_event["id"]
                    )
                    deletion_summary = await async_run_write(
                        hass, ensure_deletion_history_ledger, backend, timeline_event,
                        lifecycle_events, journal.entries(),
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "Deletion of %s was recorded in the timeline but its "
                    "database ownership metadata could not be reconciled",
                    current_entity_id,
                    exc_info=True,
                )
            else:
                _LOGGER.info(
                    "Recorded deletion of %s [registry entry %s, records=%s, intervals=%s]",
                    current_entity_id,
                    registry_entry_id,
                    deletion_summary["record_count"] if deletion_summary else 0,
                    deletion_summary["segments"] if deletion_summary else 0,
                )

            if create_deletion_repair and not await _async_resolve_restoration(timeline_event):
                async_create_deletion_issue(
                    hass, entry, timeline_event, deletion_summary
                )
            return

        if action != "update":
            return

        previous_entity_id = data.get("old_entity_id")

        # Ordinary metadata changes are not lifecycle events.

        if (
            not isinstance(previous_entity_id, str)
            or not previous_entity_id
            or previous_entity_id == current_entity_id
        ):
            return

        if registry_entry is None:
            raise RuntimeError("Rename event has no Registry Entry snapshot")

        previous_identity = registry_identity.pop(previous_entity_id, None)
        latest = timeline.latest_event(registry_entry.id)
        if (previous_identity != registry_entry.id or latest is None
                or latest["event_type"] == "delete" or latest["entity_id"] != previous_entity_id):
            raise RuntimeError("Rename event does not match the last known alias")
        registry_identity[current_entity_id] = registry_entry.id

        timeline_event = await timeline.async_append_rename(
            registry_entry.id,
            previous_entity_id,
            current_entity_id,
            event.time_fired.isoformat(),
        )
        await journal.async_register_rename_revision(timeline_event)
        await trace.async_write(
            "REGISTRY RENAME "
            f"registry={registry_entry.id} old={previous_entity_id} "
            f"new={current_entity_id} event={timeline_event['id']} "
            f"timestamp={timeline_event['event_timestamp']}"
        )

        async_sync_conflict_issues(hass, entry, journal, timeline)

        _LOGGER.info(
            "Appended rename fact %s -> %s [registry entry %s, timeline event %s]",
            previous_entity_id,
            current_entity_id,
            registry_entry.id,
            timeline_event["id"],
        )

    async def _async_clear_orphanic(manager: OrphanicManager) -> None:
        """Orphanic failures must not interrupt existing migration work."""
        try:
            await manager.async_clear_scan(source="Migrator")
        except Exception:
            _LOGGER.exception("Could not invalidate Orphanic scan results")

    def _orphanic_scan_gate() -> str | None:
        if not timeline.monitoring_healthy:
            return "Monitoring coverage is unreliable; reload Entity History Migrator"
        if registry_changes_in_progress:
            return "Migrator is processing Entity Registry changes"
        return blocking_reason(hass, journal, timeline, backend.storage_identity)

    async def async_entity_registry_updated(event: Event[dict[str, Any]], registry_entry) -> None:
        """Invalidate Orphanic and record one captured lifecycle event."""
        clear_task = None
        try:
            if orphanic_manager is not None:
                clear_task = entry.async_create_background_task(
                    hass, _async_clear_orphanic(orphanic_manager),
                    "Invalidate Orphanic scan cache",
                )
            await _async_record_registry_change(event, registry_entry)
        finally:
            if clear_task is not None:
                await clear_task

    async def _async_monitoring_failure(reason: str) -> None:
        monitoring.invalidate()
        _LOGGER.error("Monitoring coverage interrupted: %s; reload EHM", reason)
        await trace.async_write(f"MONITORING FAILED reason={reason}")
        try:
            stop = await monitoring.async_stop(datetime.now(UTC).isoformat(), clean=False)
            if stop is not None:
                await trace.async_write(f"MONITORING STOP timestamp={stop} recovered=True")
        except Exception:
            _LOGGER.exception("Could not save monitoring stop; recover watermark on restart")

    async def _async_drain_registry_events() -> None:
        """Serialize event persistence in capture order; fail closed on loss."""
        nonlocal registry_changes_in_progress
        while pending_registry_events and timeline.monitoring_healthy:
            event, snapshot = pending_registry_events.pop(0)
            try:
                await async_entity_registry_updated(event, snapshot)
            except asyncio.CancelledError:
                monitoring.invalidate()
                raise
            except Exception:
                _LOGGER.exception("Could not record Entity Registry lifecycle event")
                await _async_monitoring_failure("registry_event")
            finally:
                registry_changes_in_progress -= 1
        if not timeline.monitoring_healthy:
            registry_changes_in_progress -= len(pending_registry_events)
            pending_registry_events.clear()

    async def _async_monitoring_heartbeat() -> None:
        while not registry_listener_closed and timeline.monitoring_healthy:
            await asyncio.sleep(MONITORING_HEARTBEAT_SECONDS)
            if registry_listener_closed or not timeline.monitoring_healthy:
                break
            try:
                await monitoring.async_checkpoint(
                    datetime.now(UTC).isoformat(), pending=bool(registry_changes_in_progress),
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOGGER.exception("Could not persist monitoring watermark")
                await _async_monitoring_failure("heartbeat_storage")
                break

    async def _async_stop_monitoring() -> None:
        unsubscribe_registry()
        if heartbeat_task is not None and not heartbeat_task.done():
            # A cancelled save is treated conservatively as a recovery stop.
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
        if registry_drain_task is not None:
            await asyncio.gather(registry_drain_task, return_exceptions=True)
        try:
            stop = await monitoring.async_stop(
                monitoring_stopped_at, clean=not registry_changes_in_progress,
            )
            if stop is not None:
                await trace.async_write(
                    f"MONITORING STOP timestamp={stop} recovered={not timeline.monitoring_healthy}"
                )
        except Exception:
            monitoring.invalidate()
            _LOGGER.exception("Could not persist monitoring stop; recover watermark on restart")

    unsubscribe_update = entry.add_update_listener(_async_reload_entry)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "timeline": timeline,
        "journal": journal,
        "backend": backend,
        "unsubscribe_registry": unsubscribe_registry,
        "stop_monitoring": _async_stop_monitoring,
        "monitoring": monitoring,
        "lifecycle_pending": lambda: bool(registry_changes_in_progress),
        "unsubscribe_update": unsubscribe_update,
        "migration_delay": migration_delay,
        "registry_identity": registry_identity,
        "trace": trace,
    }

    # Replay captured events before starting the Worker. While awaiting the
    # replay, new events remain buffered in their delivery order.
    await _async_drain_registry_events()
    registry_dispatch_ready = True
    heartbeat_task = entry.async_create_background_task(
        hass, _async_monitoring_heartbeat(), "Monitoring coverage heartbeat",
    )

    async_sync_conflict_issues(hass, entry, journal, timeline)

    # Orphanic shares the backend and a read-only Migrator scan gate.
    # It never executes or modifies migration state.
    try:
        orphanic = OrphanicManager(
            hass, entry, backend, trace=trace,
            scan_gate=_orphanic_scan_gate,
        )
        await orphanic.async_load()
    except Exception:  # noqa: BLE001
        _LOGGER.exception(
            "Orphanic initialization failed; existing migration features remain available"
        )
    else:
        orphanic_manager = orphanic
        hass.data[DOMAIN][entry.entry_id]["orphanic"] = orphanic

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if entry.options.get(CONF_TRACE_LOG_ENABLED, DEFAULT_TRACE_LOG_ENABLED):
        hass.data[DOMAIN][entry.entry_id]["unregister_diagnostics"] = (
            async_register_diagnostics(hass, trace, entry=entry)
        )

    entry.async_create_background_task(
        hass,
        async_worker(hass, entry, timeline, journal, backend, trace),
        "Entity History Migrator worker",
    )

    _LOGGER.info(
        "Entity History Migrator loaded: backend=%s target=%s events=%d "
        "journal=%d delay=%ss write_enabled=%s deletion_repairs=%s",
        backend.backend_type,
        backend.target_name,
        len(timeline.entries()),
        len(journal.entries()),
        migration_delay,
        backend.write_enabled,
        create_deletion_repair,
    )

    await trace.async_write(
        f"*** SETUP DONE *** version={VERSION} duration={monotonic() - started:.3f}s",
        module="EHM",
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    started = monotonic()
    domain_data = hass.data.get(DOMAIN, {})
    entry_data = domain_data.get(entry.entry_id)
    trace = entry_data.get("trace") if entry_data is not None else None
    if trace is None:
        trace = TraceLog(
            hass, write_file=bool(
                entry.options.get(CONF_TRACE_LOG_ENABLED, DEFAULT_TRACE_LOG_ENABLED)
            ),
        )
    await trace.async_write(f"*** UNLOAD START *** version={VERSION}", module="EHM")
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        await trace.async_write(
            f"*** UNLOAD FAILED *** version={VERSION} duration={monotonic() - started:.3f}s",
            module="EHM",
        )
        return False

    domain_data = hass.data.get(DOMAIN, {})
    entry_data = domain_data.get(entry.entry_id)
    if entry_data is not None and "unregister_diagnostics" in entry_data:
        await entry_data["unregister_diagnostics"]()
    if entry_data is not None and (stop_monitoring := entry_data.get("stop_monitoring")):
        await stop_monitoring()
    entry_data = domain_data.pop(entry.entry_id, None)

    if entry_data is not None:
        entry_data["unsubscribe_registry"]()
        entry_data["unsubscribe_update"]()

    # Conflict issues describe live migration work and disappear on unload.
    # Persistent deletion notices are intentional audit notifications and stay.
    async_remove_conflict_issues(hass)

    if not domain_data:
        hass.data.pop(DOMAIN, None)

    await trace.async_write(
        f"*** UNLOAD DONE *** version={VERSION} duration={monotonic() - started:.3f}s",
        module="EHM",
    )
    return True
