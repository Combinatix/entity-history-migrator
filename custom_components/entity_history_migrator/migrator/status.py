"""Read-only diagnostic projections and Orphanic scan gate."""

from __future__ import annotations

from homeassistant.helpers import issue_registry as ir

from ..const import DOMAIN
from ..enums import JournalStatus as Status
from .repairs import ISSUE_PREFIX, DELETION_ISSUE_FAMILY

QUEUED_STATUSES = frozenset({
    Status.PENDING, Status.ANALYZING, Status.RETRY, Status.READY,
    Status.MIGRATING, Status.APPROVED_MERGE, Status.APPROVED_DELETE,
    Status.APPROVED_CUSTOM_TARGET,
})


def diagnostic_counts(journal, timeline) -> dict[str, int]:
    """Count rename revisions, not windows; terminal totals from retained journal."""
    current, history = journal.status_counts(timeline)
    return {
        "queued": sum(current[status] for status in QUEUED_STATUSES),
        "completed": history[Status.COMPLETED],
        "skipped": history[Status.IGNORED] + history[Status.NO_SOURCE],
        "failed": current[Status.FAILED],
    }


def blocking_reason(hass, journal, timeline, storage_identity: str) -> str | None:
    """Conservative scan gate, without altering Migrator or relying on sensors."""
    if not journal.healthy:
        return "Journal storage failed; reload EHM"
    current, _ = journal.status_counts(timeline)
    queued = sum(current[status] for status in QUEUED_STATUSES)
    reasons = []
    if queued:
        reasons.append(f"Unfinished migrations: {queued}")
    if current[Status.CONFLICT]:
        reasons.append(f"Unresolved migration conflicts: {current[Status.CONFLICT]}")
    if current[Status.FAILED]:
        reasons.append(f"Failed migrations: {current[Status.FAILED]}")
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
