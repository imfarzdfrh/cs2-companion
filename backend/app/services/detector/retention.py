"""Phase 02-B M2: opportunistic expiry sweep and retention cleanup.

Called from the ingestion/heartbeat hot paths (same pattern as M1's
``purge_expired_credentials``) so no worker process is required, and
*in addition to* read-time effective-status computation -- cleanup is
never the only thing standing between a stale alert and a reader.

Retention (approved policy, plan section 7.2):

* ``dedup_keys``: deleted only after ``expires_at`` (received + 30 d).
* ``match_events``: deleted after 90 days from receipt.

Idempotency safety: deleting a dedup row after 30 days cannot resurrect
an alert, because (a) the payload hash on the retained ``match_events``
row (90 d) still recognises an exact replay, and (b) beyond 90 days a
replayed ``match_found`` is older than the 300 s freshness bound and is
rejected as stale, and a replayed ``match_expired`` older than the 24 h
reconciliation window is likewise rejected. Cleanup therefore never
undermines idempotency inside the retention window.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DBSession

from app.models.database import DedupKey, Device, MatchEvent
from app.services.detector.contracts import EVENT_RETENTION_SECONDS
from app.services.detector.lifecycle import (
    REASON_HEARTBEAT_ABSENT,
    REASON_SERVER_TIMEOUT,
    effective_status,
    latest_heartbeat_session,
)

# Reasons the sweep may persist. ``validity_elapsed`` and
# ``heartbeat_stale`` stay read-time only (see lifecycle module).
_PERSISTABLE_REASONS = {REASON_SERVER_TIMEOUT, REASON_HEARTBEAT_ABSENT}


def expire_stale_alerts(
    db: DBSession,
    *,
    device_id: str | None = None,
    user_id: int | None = None,
    now: datetime | None = None,
) -> int:
    """Persist ``expired`` for stored-active found rows whose effective
    status is terminal (ceiling passed or heartbeat-confirmed absent).
    Returns the number of rows closed. Caller owns the transaction.
    """
    now = now or datetime.now(timezone.utc)
    query = select(MatchEvent).where(
        MatchEvent.kind == "match_found",
        MatchEvent.status == "active",
    )
    if device_id is not None:
        query = query.where(MatchEvent.device_id == device_id)
    if user_id is not None:
        query = query.where(MatchEvent.user_id == user_id)
    rows = db.scalars(query).all()
    closed = 0
    hb_cache: dict[str, object] = {}
    device_cache: dict[str, object] = {}

    for row in rows:
        if row.device_id not in device_cache:
            device_cache[row.device_id] = db.get(Device, row.device_id)
            hb_cache[row.device_id] = latest_heartbeat_session(db, row.device_id)
        status, reason = effective_status(
            row, device_cache[row.device_id], hb_cache[row.device_id], now
        )
        if status == "expired" and reason in _PERSISTABLE_REASONS:
            row.status = "expired"
            row.expiry_reason = reason
            row.expired_at = now
            closed += 1
    return closed


def purge_expired_detector_data(db: DBSession, *, now: datetime) -> None:
    """Delete dedup rows past their 30-day TTL and event rows past the
    90-day retention. Caller owns the transaction (no commit here)."""
    db.execute(delete(DedupKey).where(DedupKey.expires_at < now))
    cutoff = now - timedelta(seconds=EVENT_RETENTION_SECONDS)
    db.execute(delete(MatchEvent).where(MatchEvent.received_at < cutoff))
