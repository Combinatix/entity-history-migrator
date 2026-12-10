"""Database backend interface for Entity History Migrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TypedDict


class LedgerEntry(TypedDict):
    """Unchanged serialized Ledger row (segment or independent operation marker).

    Domain logic decodes segment rows into the shared HistorySegment model.
    """

    record_id: str
    registry_entry_id: str
    timeline_event_id: str
    operation_id: str
    record_type: str
    marker: str
    segment_id: str
    segment_revision: int
    segment_state: str
    logical_entity_id: str
    physical_entity_id: str
    start: str
    stop: str
    record_count: int
    created_at: str


class PhysicalHistory(TypedDict):
    """Summary of stored samples under one physical Home Assistant Entity ID."""

    entity_id: str
    record_count: int
    first_seen: str | None
    last_seen: str | None


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    """Operations supported by one history backend."""

    supports_copy: bool
    supports_delete: bool
    supports_units: bool
    supports_time_ranges: bool
    supports_ledger: bool


class HistoryBackend(ABC):
    """Abstract storage backend used by the migration engine."""

    backend_type: str
    display_name: str
    capabilities: BackendCapabilities

    def connection_details(self) -> tuple[str, ...]:
        """Safe read-only details for the Settings dialog; never include secrets."""
        return (f"Target: {self.target_name}",)

    @property
    @abstractmethod
    def target_name(self) -> str:
        """Return a short human-readable storage target name."""

    @property
    def storage_identity(self) -> str:
        """Identify the store to which a persisted deletion approval applies."""
        return f"{self.backend_type}:{self.target_name}"

    @property
    @abstractmethod
    def write_enabled(self) -> bool:
        """Return whether destructive/write operations are currently enabled."""

    @abstractmethod
    def verify_connection(self) -> None:
        """Raise when the configured history store is not readable."""

    @abstractmethod
    def count_records_and_units(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> tuple[int, set[str]]:
        """Return record count and historical units for one exact interval."""

    def count_records(self, entity_id: str, *, start: str, stop: str) -> int:
        """Return record count for one exact interval."""
        records, _ = self.count_records_and_units(
            entity_id,
            start=start,
            stop=stop,
        )
        return records

    def count_all_records(self, entity_id: str) -> int:
        """Count all physical field records independently of ownership or time bounds."""
        raise NotImplementedError("Backend cannot count complete physical history")

    @abstractmethod
    def count_measurements(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> int:
        """Return the number of distinct Home Assistant state measurements."""

    @abstractmethod
    def list_physical_history(self) -> dict[str, PhysicalHistory]:
        """Inventory all stored physical Entity IDs.

        Return one read-only summary per complete domain.entity_id, including
        raw record counts and actual first/last sample timestamps in UTC.
        Implementation details and query language belong to the backend.
        This inventory does not consult the migration Timeline, Journal, or Ledger.
        """

    @abstractmethod
    def count_all_history(self, entity_id: str) -> int:
        """Return all historical records currently stored for an entity."""

    @abstractmethod
    def history_time_bounds(
        self, entity_id: str
    ) -> tuple[str | None, str | None]:
        """Return the first and last sample timestamps for the full entity history.

        The timestamps describe all history currently stored for the physical
        entity ID, independently of the time windows involved in a migration.
        Returned values are ISO-8601 UTC strings, or ``None`` when no history
        exists.
        """

    def history_time_bounds_exact(self, entity_id: str) -> tuple[str | None, str | None]:
        """Return full physical first/last timestamps without precision loss."""
        raise NotImplementedError("Backend cannot query exact history bounds")

    @abstractmethod
    def copy_records(
        self,
        source_entity_id: str,
        target_entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> None:
        """Copy one exact historical interval to another entity ID.

        Implementations must make this operation idempotent for the same
        source, target and time range because the engine may repeat COPY after
        an interrupted migration.
        """

    @abstractmethod
    def delete_records(
        self,
        entity_id: str,
        *,
        start: str,
        stop: str,
    ) -> None:
        """Delete one exact historical interval for an entity ID."""

    def ledger_schema_version(self) -> int | None:
        """Read the exact instance Ledger schema without modifying data."""
        raise NotImplementedError("Backend cannot inspect Ledger schema")

    def export_ledger(self) -> str:
        """Export the exact active Ledger, including initialization and audit data."""
        raise NotImplementedError("Backend cannot export Ledger")

    def ledger_export_matches(self, expected_export: str) -> bool:
        return self.export_ledger() == expected_export

    def assert_ledger_reset_safe(self) -> None:
        """Reject unresolved operation evidence before a metadata reset."""
        raise NotImplementedError("Backend cannot verify Ledger reset safety")

    def reset_ledger(self, expected_export: str) -> None:
        """Remove only the active Ledger after validating its reviewed export."""
        raise NotImplementedError("Backend cannot reset Ledger")

    def has_ledger_records(self) -> bool:
        """Check the exact active Ledger, independent of registry identity."""
        raise NotImplementedError("Backend cannot verify empty Ledger")

    def initialize_ledger(self, fresh: bool) -> bool:
        """Verify the instance Ledger marker or initialize a fresh Ledger.

        Return True only when a new marker was written. Never adopt a Ledger
        with history into empty local ownership metadata.
        """
        raise NotImplementedError("Backend cannot initialize instance Ledger")

    def list_ledger_entries_by_physical(self, entity_id: str) -> list[LedgerEntry]:
        """Return historical Ledger evidence for a physical alias across owners.

        These are audit rows, not effective ownership or permission to write.
        Resolve the full history of each matching identity before using them.
        """
        raise NotImplementedError("Backend cannot query physical Ledger evidence")

    def list_ledger_entries_by_logical(self, entity_id: str) -> list[LedgerEntry]:
        """Find original aliases, including archived Unknown history."""
        raise NotImplementedError("Backend cannot query logical aliases")

    def list_ledger_entries_by_segment(self, segment_id: str) -> list[LedgerEntry]:
        """Read every revision, irrespective of owner or location."""
        raise NotImplementedError("Backend cannot query segment revisions")

    def list_ledger_entries_by_segments(self, segment_ids: set[str]) -> list[LedgerEntry]:
        """Read complete revisions of the requested segments; implementations may batch."""
        return [row for sid in sorted(segment_ids) for row in self.list_ledger_entries_by_segment(sid)]

    def list_ledger_entries_by_operation(self, operation_id: str) -> list[LedgerEntry]:
        """Read all snapshots and markers for an operation."""
        raise NotImplementedError("Backend cannot query operation evidence")

    @abstractmethod
    def list_ledger_entries(self, registry_entry_id: str) -> list[LedgerEntry]:
        """Return append-only migration metadata for one registry identity."""

    @abstractmethod
    def append_ledger_entry(self, entry: LedgerEntry) -> None:
        """Append one migration metadata record idempotently."""
