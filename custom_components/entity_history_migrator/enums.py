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
