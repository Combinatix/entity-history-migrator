"""Read-only diagnostic projections and Orphanic scan gate."""

from __future__ import annotations

from collections import Counter

from homeassistant.helpers import issue_registry as ir

from ..const import (
    DOMAIN, STATUS_PENDING, STATUS_ANALYZING, STATUS_RETRY, STATUS_READY,
    STATUS_MIGRATING, STATUS_APPROVED_MERGE, STATUS_APPROVED_DELETE,
    STATUS_APPROVED_CUSTOM_TARGET, STATUS_COMPLETED, STATUS_CONFLICT,
    STATUS_IGNORED, STATUS_NO_SOURCE, STATUS_FAILED,
)
from .repairs import ISSUE_PREFIX, DELETION_ISSUE_FAMILY

QUEUED_STATUSES = frozenset({
    STATUS_PENDING, STATUS_ANALYZING, STATUS_RETRY, STATUS_READY,
    STATUS_MIGRATING, STATUS_APPROVED_MERGE, STATUS_APPROVED_DELETE,
    STATUS_APPROVED_CUSTOM_TARGET,
})


def diagnostic_counts(journal, timeline) -> dict[str, int]:
    """Count rename revisions, not windows; terminal totals from retained journal."""
    current = Counter(entry["status"] for entry in journal.current_entries(timeline))
    history = Counter(entry["status"] for entry in journal.entries())
    return {
        "queued": sum(current[status] for status in QUEUED_STATUSES),
        "completed": history[STATUS_COMPLETED],
        "skipped": history[STATUS_IGNORED] + history[STATUS_NO_SOURCE],
        "failed": current[STATUS_FAILED],
    }


def blocking_reason(hass, journal, timeline, storage_identity: str) -> str | None:
    """Conservative scan gate, without altering Migrator or relying on sensors."""
    if not journal.healthy:
        return "Journal storage failed; reload EHM"
    current = Counter(entry["status"] for entry in journal.current_entries(timeline))
    queued = sum(current[status] for status in QUEUED_STATUSES)
    reasons = []
    if queued:
        reasons.append(f"Unfinished migrations: {queued}")
    if current[STATUS_CONFLICT]:
        reasons.append(f"Unresolved migration conflicts: {current[STATUS_CONFLICT]}")
    if current[STATUS_FAILED]:
        reasons.append(f"Failed migrations: {current[STATUS_FAILED]}")
    issue_count = sum(
        1 for domain, issue_id in ir.async_get(hass).issues
        if domain == DOMAIN and issue_id.startswith((ISSUE_PREFIX, DELETION_ISSUE_FAMILY))
    )
    if issue_count:
        reasons.append(f"Open Migrator issues: {issue_count}")
    deletion_count = sum(
        1 for event in timeline.deletion_events()
        if (request := journal.deletion_request(storage_identity, str(event["id"])))
        is not None and request["status"] in {"queued", "review", "failed"}
    )
    if deletion_count:
        reasons.append(f"Unfinished deletion decisions: {deletion_count}")
    return "; ".join(reasons) or None
