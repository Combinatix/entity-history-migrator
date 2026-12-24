"""Schema admission and explicitly reviewed metadata reset.

HA Store's integer version is the local schema version. The Ledger's
initialization field is its schema version. Read raw envelopes before Store
can attempt a migration or return an empty result for an incompatible file.
No ownership/history migration takes place in this module.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.components.repairs import RepairsFlow, RepairsFlowResult
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.instance_id import async_get as async_get_instance_id

from .backends import create_backend
from .migrator.eventor import storage as eventor_storage
from .storage_snapshot import LocalState, read_snapshots
from .helpers import async_run_write
from .const import (
    DOMAIN, MONITORING_STORAGE_KEY, MONITORING_SCHEMA_VERSION,
    ORPHANIC_STORAGE_KEY, ORPHANIC_SCHEMA_VERSION, LEDGER_SCHEMA_VERSION,
)

_LOGGER = logging.getLogger(__name__)
ISSUE_ID = "storage_schema"
_LOCK_KEY = f"{DOMAIN}_storage_reset_lock"
BACKUP_DIR = "ehm_metadata_backups"
_LOCAL = {
    "Monitoring": (MONITORING_STORAGE_KEY, MONITORING_SCHEMA_VERSION),
    "Orphanic": (ORPHANIC_STORAGE_KEY, ORPHANIC_SCHEMA_VERSION),
}
_REQUIRED = {**eventor_storage.versions(),
             **{name: version for name, (_, version) in _LOCAL.items()},
             "Ledger": LEDGER_SCHEMA_VERSION}
_COHORT = {"Timeline", "Journal", "Monitoring", "Ledger"}


@dataclass(frozen=True)
class ResetPlan:
    versions: dict[str, int | None]
    scope: tuple[str, ...]
    local: dict[str, LocalState]
    storage_identity: str
    ledger_measurement: str
    migrations: tuple[tuple[str, str, str], ...] = ()

    @property
    def migration_summary(self) -> str:
        return eventor_storage.migration_summary(self.local, self.migrations)

    @property
    def version_summary(self) -> str:
        return "\n".join(
            f"- {name}: {self.versions[name] if self.versions[name] is not None else 'absent'}"
            f" → {required}"
            for name, required in _REQUIRED.items()
        )

    @property
    def fingerprint(self) -> str:
        info = {
            "migrations": self.migrations, "versions": self.versions, "scope": self.scope,
            "storage_identity": self.storage_identity, "ledger": self.ledger_measurement,
            "local": {name: state.fingerprint
                      for name, state in self.local.items()},
        }
        return hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()


def reset_scope(versions: dict[str, int | None]) -> tuple[str, ...]:
    """Future schemas are never reset by an older executable."""
    older = set()
    for name, required in _REQUIRED.items():
        actual = versions[name]
        if actual is None:
            continue
        if type(actual) is not int or actual < 1:
            raise ValueError(f"Invalid {name} schema")
        if actual > required:
            raise ValueError(f"{name} schema {actual} is newer than supported {required}; upgrade EHM")
        if actual < required:
            older.add(name)
    if older & {"Timeline", "Journal", "Ledger"}:
        older |= _COHORT
    return tuple(name for name in _REQUIRED if name in older)


def inspect_storage(directory: Path, backend) -> ResetPlan:
    local = eventor_storage.inspect_storage(directory)
    local.update(read_snapshots(directory, _LOCAL))
    ledger = backend.ledger_schema_version()
    versions = {name: local[name].version if name in local else None for name in _REQUIRED if name != "Ledger"}
    versions["Ledger"] = ledger
    scope = reset_scope(versions)
    # Detect a lost/partially reset cohort. Never turn missing evidence into a reset.
    if ledger is None and any(name in local for name in ("Timeline", "Journal", "Monitoring")):
        raise ValueError("Instance Ledger is missing while local ownership metadata exists")
    if "Timeline" not in local and (
            "Journal" in local or "Monitoring" in local or
            (ledger is not None and backend.has_ledger_records())):
        raise ValueError("Timeline is missing while dependent ownership metadata exists")
    migrations = ()
    if set(scope) & {"Timeline", "Journal", "Ledger"}:
        migrations = eventor_storage.inspect_reset(local)
        backend.assert_ledger_reset_safe(reviewed=migrations)
    return ResetPlan(versions, scope, local, backend.storage_identity, backend.ledger_measurement, migrations)


def _write_backup(path: Path, raw: bytes) -> None:
    """Create, sync and read back a backup; never overwrite existing files."""
    with path.open("xb") as stream:
        os.chmod(path, 0o600)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    if path.read_bytes() != raw:
        raise IOError("Metadata backup verification failed")


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def execute_reset(directory: Path, backup_root: Path, backend,
                  plan: ResetPlan, ledger_export: str | None, accepted: str | None = None) -> Path:
    """Backup all affected metadata before changing anything.

    The caller holds the shared admission lock while EHM is not loaded.
    A partially completed reset is a manual recovery situation, not permission
    to initialize over surviving metadata.
    """
    if plan.migrations and accepted != plan.fingerprint:
        raise ValueError("Advanced reset requires acceptance of this exact plan")
    current = inspect_storage(directory, backend)
    if not plan.scope or current.fingerprint != plan.fingerprint:
        raise ValueError("Storage reset plan changed; review again")
    if "Ledger" in plan.scope:
        if ledger_export is None or not backend.ledger_export_matches(ledger_export):
            raise ValueError("Ledger changed after review; reset is blocked")
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup_root.is_symlink():
        raise ValueError("Backup root must not be a symbolic link")
    _sync_directory(backup_root.parent)
    backup = backup_root / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex)
    backup.mkdir(mode=0o700)
    for name in plan.scope:
        if name in current.local:
            state = current.local[name]
            if name in _LOCAL:
                state.export_storage(backup, _write_backup)
            else:
                eventor_storage.export_storage(name, state, backup, _write_backup)
    if ledger_export is not None:
        _write_backup(backup / (plan.ledger_measurement + ".csv"), ledger_export.encode("utf-8"))
    _write_backup(backup / "manifest.json", json.dumps({
        "scope": plan.scope, "versions": plan.versions, "abandoned_migrations": plan.migrations,
        "storage_identity": plan.storage_identity, "ledger_measurement": plan.ledger_measurement,
        "fingerprint": plan.fingerprint, "target": backend.target_name,
        "ledger_export_format": "InfluxDB annotated CSV; retain original tags, types and timestamps",
    }, indent=2).encode("utf-8"))
    _sync_directory(backup)
    _sync_directory(backup_root)
    # Revalidate all local files before deleting the active measurement.
    if inspect_storage(directory, backend).fingerprint != plan.fingerprint:
        raise ValueError("Local metadata changed during backup; reset is blocked")
    if "Ledger" in plan.scope:
        backend.reset_ledger(ledger_export, reviewed=plan.migrations)
    for name in plan.scope:
        state = current.local.get(name)
        if state is not None:
            if name in _LOCAL:
                state.reset_storage(name)
            else:
                eventor_storage.reset_storage(name, state)
    _sync_directory(directory)
    _LOGGER.warning("Reset EHM metadata only: %s; backup=%s", ", ".join(plan.scope), backup)
    return backup


def _lock(hass) -> asyncio.Lock:
    return hass.data.setdefault(_LOCK_KEY, asyncio.Lock())


def _directory(hass) -> Path:
    return Path(hass.config.path(".storage"))


def _issue(hass, entry, *, plan=None, error=None) -> None:
    fixable = plan is not None and bool(plan.scope)
    ir.async_create_issue(
        hass, DOMAIN, ISSUE_ID, is_fixable=fixable, is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="storage_schema" if fixable else "storage_schema_blocked",
        translation_placeholders=(
            {"scope": ", ".join(plan.scope), "versions": plan.version_summary}
            if fixable else {"reason": str(error)}
        ),
        data={"repair_type": "storage_schema", "entry_id": entry.entry_id},
    )


async def async_storage_preflight(hass, entry, backend) -> bool:
    """Block before any Store load, registry listener or Worker starts."""
    async with _lock(hass):
        try:
            plan = await hass.async_add_executor_job(inspect_storage, _directory(hass), backend)
        except ValueError as err:
            _issue(hass, entry, error=err)
            _LOGGER.error("Storage admission blocked: %s", err)
            return False
        if plan.scope:
            _issue(hass, entry, plan=plan)
            _LOGGER.error("Incompatible EHM metadata: %s", ", ".join(plan.scope))
            return False
        ir.async_delete_issue(hass, DOMAIN, ISSUE_ID)
        return True


class StorageResetRepairFlow(RepairsFlow):
    """Available even when the integration setup has failed."""

    def _entry(self):
        entry = self.hass.config_entries.async_get_entry((self.data or {}).get("entry_id"))
        if (entry is None or entry.domain != DOMAIN
                or entry.state is not ConfigEntryState.SETUP_ERROR):
            return None
        runtime = self.hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        if any(not task.done() for task in runtime.get("processing_tasks", ())):
            return None
        return entry

    async def _backend(self, entry):
        backend = create_backend(
            self.hass, entry, ha_instance_id=await async_get_instance_id(self.hass),
        )
        if backend is None:
            raise ValueError("The configured history connection is unavailable")
        return backend

    async def async_step_init(self, user_input=None) -> RepairsFlowResult:
        async with _lock(self.hass):
            entry = self._entry()
            if entry is None:
                return self.async_abort(reason="storage_reset_not_stopped")
            try:
                backend = await self._backend(entry)
                plan = await self.hass.async_add_executor_job(
                    inspect_storage, _directory(self.hass), backend,
                )
                if not plan.scope:
                    return self.async_abort(reason="storage_reset_stale")
                export = None
                if "Ledger" in plan.scope:
                    export = await self.hass.async_add_executor_job(backend.export_ledger)
            except Exception:
                _LOGGER.exception("Cannot prepare EHM storage reset")
                return self.async_abort(reason="storage_reset_failed")
            self._plan = plan
            self._export = export
        if plan.migrations:
            self._target = backend.target_name
            return await self.async_step_advanced_reset()
        return self.async_show_menu(
            step_id="init", menu_options=["confirm_reset"],
            description_placeholders={
                "scope": ", ".join(plan.scope), "versions": plan.version_summary,
                "backup": BACKUP_DIR, "target": backend.target_name,
                "ledger": plan.ledger_measurement if "Ledger" in plan.scope else "Not affected",
            },
        )

    async def async_step_advanced_reset(self, user_input=None) -> RepairsFlowResult:
        plan = getattr(self, "_plan", None)
        if not plan or not plan.migrations:
            return self.async_abort(reason="storage_reset_stale")
        if user_input and user_input.get("accept_risk") is True:
            return await self._async_reset(accepted=plan.fingerprint)
        return self.async_show_form(
            step_id="advanced_reset", last_step=True,
            data_schema=vol.Schema({vol.Required("accept_risk", default=False): bool}),
            errors={"accept_risk": "risk_required"} if user_input is not None else {},
            description_placeholders={
                "count": str(len(plan.migrations)), "details": plan.migration_summary,
                "scope": ", ".join(plan.scope), "versions": plan.version_summary,
                "target": self._target, "ledger": plan.ledger_measurement, "backup": BACKUP_DIR,
            },
        )

    async def async_step_confirm_reset(self, user_input=None) -> RepairsFlowResult:
        return await self._async_reset()

    async def _async_reset(self, *, accepted: str | None = None) -> RepairsFlowResult:
        async with _lock(self.hass):
            entry = self._entry()
            if entry is None:
                return self.async_abort(reason="storage_reset_not_stopped")
            plan = getattr(self, "_plan", None)
            if plan is None or accepted != (plan.fingerprint if plan.migrations else None):
                return self.async_abort(reason="storage_reset_stale")
            # Consume the preview before the first await, including on failure.
            export = self._export
            del self._plan, self._export
            try:
                backend = await self._backend(entry)
                backup = await async_run_write(
                    self.hass, execute_reset, _directory(self.hass),
                    Path(self.hass.config.path(BACKUP_DIR)), backend, plan, export, accepted,
                )
            except Exception:
                _LOGGER.exception("EHM metadata reset failed; inspect backups before retrying")
                return self.async_abort(reason="storage_reset_failed")
        # Reload outside the lock; setup performs a new independent preflight.
        try:
            loaded = await self.hass.config_entries.async_reload(entry.entry_id)
        except Exception:
            _LOGGER.exception("Metadata reset finished, but reload failed; backup=%s", backup)
            return self.async_abort(reason="storage_reset_reload_failed")
        if not loaded or entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="storage_reset_reload_failed")
        return self.async_create_entry(data={})
