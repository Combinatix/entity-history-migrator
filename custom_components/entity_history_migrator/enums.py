"""Shared component interfaces; persisted Journal values remain unchanged."""

from enum import StrEnum


class RepairDecision(StrEnum):
    """User decisions in Migrator Repairs, not execution instructions."""

    KEEP = "keep"
    DELETE = "delete"
    ARCHIVE = "archive"
    IGNORE = "ignore"
    MERGE = "merge"


class WorkerInstruction(StrEnum):
    """Admitted history operations; each caller restricts its allowed subset."""

    MIGRATE = "ready"
    DELETE_CONFLICT_AND_MIGRATE = "delete"
    ARCHIVE_AND_MIGRATE = "custom_target"
    KEEP_HISTORY = "keep"
    DELETE_HISTORY = "delete_history"
    MERGE = "merge"


class JournalStatus(StrEnum):
    """Lifecycle and Rename processing states persisted verbatim in Journal v5."""

    HANDLED = "handled"
    PENDING = "pending"
    ANALYZING = "analyzing"
    RETRY = "retry"
    READY = "ready"
    MIGRATING = "migrating"
    COMPLETED = "completed"
    CONFLICT = "conflict"
    NO_SOURCE = "no_source"
    FAILED = "failed"
    SUPERSEDED = "superseded"
    APPROVED_MERGE = "approved_merge"
    APPROVED_DELETE = "approved_delete"
    APPROVED_CUSTOM_TARGET = "approved_custom_target"
    IGNORED = "ignored"
