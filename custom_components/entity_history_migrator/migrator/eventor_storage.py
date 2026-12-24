"""Offline Eventor operations. Run in the reset coordinator's executor."""
from __future__ import annotations

from pathlib import Path

from ..const import (
    TIMELINE_STORAGE_KEY, TIMELINE_SCHEMA_VERSION,
    JOURNAL_STORAGE_KEY, JOURNAL_SCHEMA_VERSION,
)
from ..storage_snapshot import LocalState, read_snapshots

_STORES = {
    "Timeline": (TIMELINE_STORAGE_KEY, TIMELINE_SCHEMA_VERSION),
    "Journal": (JOURNAL_STORAGE_KEY, JOURNAL_SCHEMA_VERSION),
}


def versions() -> dict[str, int]:
    return {name: version for name, (_, version) in _STORES.items()}


def inspect_storage(directory: Path) -> dict[str, LocalState]:
    return read_snapshots(directory, _STORES)


def export_storage(name: str, state: LocalState, backup: Path, writer) -> None:
    if state.path.name != _STORES[name][0]:
        raise ValueError("Unexpected Eventor backup source")
    state.export_storage(backup, writer)


def reset_storage(name: str, state: LocalState) -> None:
    if state.path.name != _STORES[name][0]:
        raise ValueError("Unexpected Eventor reset target")
    state.reset_storage(name)


def migration_summary(local: dict[str, LocalState], migrations: tuple[tuple[str, str, str], ...]) -> str:
    rows = {r.get("operation_id"): r for r in local["Journal"].data["entries"]
            if isinstance(r.get("operation_id"), str)}
    return "\n".join(
        f"- `{rows[op]['old_entity_id']}` → `{rows[op]['new_entity_id']}` "
        f"({rows[op]['status']}, `{op}`)"
        for _, _, op in migrations
    )


def inspect_reset(local: dict[str, LocalState]) -> tuple[tuple[str, str, str], ...]:
    """Inspect raw old metadata only for evidence of unfinished operations.

    This is not a legacy loader. Unknown or incomplete evidence is a blocker.
    """
    if "Journal" not in local:
        timeline = local.get("Timeline")
        if timeline and isinstance(timeline.data, list) and any(
                isinstance(event, dict) and event.get("event_type") == "rename"
                for event in timeline.data):
            raise ValueError("Timeline has renames without Journal; restore matching metadata")
        return ()
    data = local["Journal"].data
    if (not isinstance(data, dict) or not isinstance(data.get("entries"), list)
            or not isinstance(data.get("deletion_requests"), list)):
        raise ValueError("Cannot establish that the old Journal has no unfinished operations")
    if data["deletion_requests"]:
        raise ValueError("Journal contains unfinished deletion requests; resolve them before reset")
    migrations = []
    timeline = local.get("Timeline")
    for row in data["entries"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid Journal operation evidence")
        attempts = row.get("write_attempts", 0)
        if type(attempts) is not int or attempts < 0:
            raise ValueError("Invalid Journal write attempts")
        if row.get("status") == "migrating" or (
                (attempts or row.get("write_started_at")) and row.get("status") != "completed"):
            identity = tuple(row.get(k) for k in ("registry_entry_id", "timeline_event_id", "operation_id"))
            if (row.get("module") != "migrator" or row.get("status") not in
                    ("failed", "migrating", "superseded") or not attempts
                    or not all(isinstance(v, str) and v.strip() for v in identity)
                    or not timeline or not isinstance(timeline.data, list)
                    or not all(isinstance(row.get(k), str) and row[k].strip()
                               for k in ("old_entity_id", "new_entity_id", "write_started_at"))):
                raise ValueError("Incomplete migration identity or state; reset is blocked")
            owner, event_id, op = identity
            matches = [e for e in timeline.data if isinstance(e, dict) and e.get("id") == event_id]
            if (len(matches) != 1 or matches[0].get("event_type") != "rename"
                    or matches[0].get("registry_entry_id") != owner
                    or matches[0].get("previous_entity_id") != row["old_entity_id"]
                    or matches[0].get("entity_id") != row["new_entity_id"]
                    or any(other is not row and isinstance(other, dict) and
                           (other.get("operation_id") == op or other.get("timeline_event_id") == event_id)
                           for other in data["entries"])):
                raise ValueError("Migration does not match a unique Timeline rename; reset is blocked")
            migrations.append(identity)
    return tuple(migrations)
