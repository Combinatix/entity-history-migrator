"""Orphanic: independent, read-only InfluxDB orphan inventory.

This component deliberately never examines the migration Timeline, Journal or
Ledger. A physical Entity ID is orphaned if it has InfluxDB samples but no
current matching Home Assistant Entity Registry entry.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import logging
from typing import Any

from influxdb_client import InfluxDBClient

from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import selector
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .backends.influxdb_flux import InfluxConnectionSettings
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.orphanic"
_ISSUE_ID = "orphanic_detection"
_EPOCH = "1970-01-01T00:00:00Z"


def _format_time(value: str | None) -> str:
    """Format an Influx timestamp using the configured HA timezone."""
    if not value:
        return "—"
    try:
        parsed = dt_util.parse_datetime(value)
        return dt_util.as_local(parsed).strftime("%Y-%m-%d %H:%M:%S %Z") if parsed else "—"
    except (TypeError, ValueError):
        return "—"


def _flux_literal(value: str) -> str:
    """Quote Flux string literals safely."""
    import json

    return json.dumps(value, ensure_ascii=False)


def _inventory_query(bucket: str) -> str:
    """Server-side counts and temporal bounds grouped by physical ID.

    Only domain/entity_id tags matter. Strip _value before grouping to avoid
    mixing incompatible Influx field types across measurement series.
    """
    return (
        f'base = from(bucket: {_flux_literal(bucket)})\n'
        f'  |> range(start: time(v: "{_EPOCH}"))\n'
        '  |> filter(fn: (r) => exists r.domain and exists r.entity_id)\n'
        '  |> keep(columns: ["domain", "entity_id", "_time"])\n'
        '  |> group(columns: ["domain", "entity_id"])\n'
        # Flux count() cannot aggregate a time-typed column. Supply one
        # numeric constant per historical record and count those instead.
        'base |> map(fn: (r) => ({ r with _value: 1 }))\n'
        '  |> count(column: "_value")\n'
        '  |> rename(columns: {_value: "record_count"})\n'
        '  |> yield(name: "count")\n'
        'base |> min(column: "_time") |> yield(name: "first")\n'
        'base |> max(column: "_time") |> yield(name: "last")\n'
    )


def _read_inventory(settings: InfluxConnectionSettings) -> dict[str, dict[str, Any]]:
    """Perform one read-only Flux inventory query in an executor thread."""
    client = InfluxDBClient(
        url=settings["url"],
        token=settings["token"],
        org=settings["organization"],
        verify_ssl=settings["verify_ssl"],
        timeout=180_000,
    )
    try:
        tables = client.query_api().query(
            _inventory_query(settings["bucket"]), org=settings["organization"]
        )
        records: dict[str, dict[str, Any]] = {}
        for table in tables:
            for row in table.records:
                domain = row.values.get("domain")
                object_id = row.values.get("entity_id")
                if not isinstance(domain, str) or not isinstance(object_id, str):
                    continue
                if not domain or not object_id:
                    continue
                entity_id = f"{domain}.{object_id}"
                item = records.setdefault(
                    entity_id,
                    {"entity_id": entity_id, "record_count": 0,
                     "first_seen": None, "last_seen": None},
                )
                result = row.values.get("result")
                if result == "count":
                    item["record_count"] = int(row.values.get("record_count") or 0)
                elif result in {"first", "last"}:
                    timestamp = row.values.get("_time")
                    if isinstance(timestamp, datetime):
                        stamp = timestamp.astimezone(UTC).isoformat()
                    elif timestamp is not None:
                        stamp = str(timestamp)
                    else:
                        continue
                    item["first_seen" if result == "first" else "last_seen"] = stamp
        return {
            entity_id: row for entity_id, row in records.items()
            if int(row["record_count"]) > 0
        }
    finally:
        client.close()


class OrphanicManager:
    """Owns only Orphanic scan results and an independent ignore list."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        settings: InfluxConnectionSettings,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.settings = settings
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY)
        self._records: dict[str, dict[str, Any]] = {}
        self._ignored: set[str] = set()
        self._last_scan: str | None = None
        self._last_error: str | None = None
        self._store_lock = asyncio.Lock()
        self._scan_task: asyncio.Task[None] | None = None
        # A change of target must never reapply old scan results or ignores.
        import hashlib
        import json
        identity = json.dumps(
            [settings["url"], settings["organization"], settings["bucket"]]
        )
        self._storage_identity = hashlib.sha256(identity.encode("utf-8")).hexdigest()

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
                _read_inventory, self.settings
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
    """One issue with multi-selection and a fresh recheck action."""

    def _manager(self) -> OrphanicManager | None:
        data = self.data or {}
        entry_id = data.get("entry_id")
        loaded = self.hass.data.get(DOMAIN, {}).get(entry_id, {})
        manager = loaded.get("orphanic")
        return manager if isinstance(manager, OrphanicManager) else None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> RepairsFlowResult:
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        items = manager.active_records
        if not items:
            return self.async_abort(reason="orphanic_no_items")
        detail_lines = [
            f"- `{r['entity_id']}` — {int(r.get('record_count', 0)):,} records; "
            f"{_format_time(r.get('first_seen'))} → {_format_time(r.get('last_seen'))}"
            for r in items[:20]
        ]
        if len(items) > 20:
            detail_lines.append(f"- … and {len(items) - 20} more (see Ignore selected)")
        return self.async_show_menu(
            step_id="init",
            menu_options=["recheck", "ignore_selected"],
            description_placeholders={
                "count": str(len(items)),
                "last_scan": _format_time(manager.last_scan),
                "details": "\n".join(detail_lines),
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
        manager = self._manager()
        if manager is None:
            return self.async_abort(reason="integration_not_loaded")
        available = [r["entity_id"] for r in manager.active_records]
        if not available:
            return self.async_abort(reason="orphanic_no_items")
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = user_input.get("entity_ids", [])
            if not selected or not set(selected).issubset(available):
                errors["entity_ids"] = "invalid_selection"
            else:
                try:
                    accepted = await manager.async_ignore(selected)
                    if accepted:
                        return self.async_abort(reason="orphanic_ignore_saved")
                    errors["base"] = "stale_selection"
                except Exception:
                    _LOGGER.exception("Failed to save Orphanic ignore list")
                    errors["base"] = "save_failed"
        return self.async_show_form(
            step_id="ignore_selected",
            data_schema=vol.Schema({
                vol.Required("entity_ids"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=available,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            }),
            errors=errors,
        )
