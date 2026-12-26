"""Phase 02-B M2: server-side match lifecycle and effective status.

Stored status on a ``match_found`` row is only ``active | expired``.
Actionability is always recomputed at read time (never trusting the
stored row alone), from three independent clocks (plan section 4.1):

* actionable deadline -- ``occurred_at_utc + 120 s``
  (``DEFAULT_ALERT_VALIDITY_SECONDS``): after this the alert is no
  longer presented as actionable, even if the prompt is still visible.
* absolute ceiling -- ``occurred_at_utc + 300 s``
  (``ABSOLUTE_ALERT_CEILING_SECONDS``): a hard safety bound on how long
  an alert may ever read as live. It is NOT an assumed CS2 acceptance
  countdown; no countdown is ever exposed.
* heartbeat freshness -- the device's last heartbeat must be < 90 s old
  (``HEARTBEAT_FRESHNESS_SECONDS``), and a *running* heartbeat received
  after the alert that reports a different (or no) ``active_event_id``
  closes the alert as ``heartbeat_absent`` (the lost-expiry path).

First failure wins. Effective reasons ``validity_elapsed`` and
``heartbeat_stale`` are read-time only (never persisted: a heartbeat
resuming inside the actionable window may make the alert actionable
again, which is presence recovery, not resurrection of a detector-
expired match). ``server_timeout`` and ``heartbeat_absent`` may be
persisted by the sweep/heartbeat paths.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from app.api.security import utc
from app.models.database import DetectorSession, Device, MatchEvent
from app.services.detector.contracts import (
    ABSOLUTE_ALERT_CEILING_SECONDS,
    DEFAULT_ALERT_VALIDITY_SECONDS,
    HEARTBEAT_FRESHNESS_SECONDS,
)

REASON_SERVER_TIMEOUT = "server_timeout"
REASON_VALIDITY_ELAPSED = "validity_elapsed"
REASON_HEARTBEAT_STALE = "heartbeat_stale"
REASON_HEARTBEAT_ABSENT = "heartbeat_absent"
REASON_DEVICE_REVOKED = "device_revoked"


def actionable_valid_until(occurred_at_utc: datetime) -> datetime:
    return utc(occurred_at_utc) + timedelta(seconds=DEFAULT_ALERT_VALIDITY_SECONDS)


def absolute_valid_until(occurred_at_utc: datetime) -> datetime:
    return utc(occurred_at_utc) + timedelta(seconds=ABSOLUTE_ALERT_CEILING_SECONDS)


def latest_heartbeat_session(
    db: DBSession, device_id: str
) -> DetectorSession | None:
    """The session row holding the device's most recent heartbeat."""
    return db.scalar(
        select(DetectorSession)
        .where(
            DetectorSession.device_id == device_id,
            DetectorSession.last_heartbeat_at.isnot(None),
        )
        .order_by(DetectorSession.last_heartbeat_at.desc())
        .limit(1)
    )


def effective_status(
    row: MatchEvent,
    device: Device | None,
    latest_hb: DetectorSession | None,
    now: datetime,
) -> tuple[str, str | None]:
    """Effective ``(status, expiry_reason)`` for a found row at ``now``."""
    if row.status == "expired":
        return "expired", row.expiry_reason
    if device is not None and device.status == "revoked":
        return "expired", REASON_DEVICE_REVOKED
    occurred = utc(row.occurred_at_utc)
    if now > absolute_valid_until(occurred):
        return "expired", REASON_SERVER_TIMEOUT
    if now > actionable_valid_until(occurred):
        return "expired", REASON_VALIDITY_ELAPSED
    # Heartbeat freshness: a device that never heartbeated counts the
    # alert's own receipt as its liveness proof (the detector flushed
    # heartbeat-first on reconnect, but a synthetic/test detector may
    # send events without ever heartbeating).
    if device is not None and device.last_heartbeat_at is not None:
        freshness_ref = utc(device.last_heartbeat_at)
    else:
        freshness_ref = utc(row.received_at)
    if (now - freshness_ref).total_seconds() > HEARTBEAT_FRESHNESS_SECONDS:
        return "expired", REASON_HEARTBEAT_STALE
    # Lost-expiry path: a fresh *running* heartbeat received after this
    # alert was accepted reports a different active event (or none).
    if (
        latest_hb is not None
        and latest_hb.heartbeat_state == "running"
        and latest_hb.last_heartbeat_at is not None
        and utc(latest_hb.last_heartbeat_at) > utc(row.received_at)
        and latest_hb.last_active_event_id != row.event_id
    ):
        return "expired", REASON_HEARTBEAT_ABSENT
    return "active", None


def serialize_match_event(
    row: MatchEvent,
    device: Device | None,
    latest_hb: DetectorSession | None,
    now: datetime,
) -> dict:
    """Owner-facing serialization. Never exposes detector-local
    monotonic values or a fabricated countdown."""
    if row.kind == "match_found":
        status, reason = effective_status(row, device, latest_hb, now)
    else:
        status, reason = "expired", row.expiry_reason
    return {
        "match_event_id": row.id,
        "kind": row.kind,
        "event_id": row.event_id,
        "device_id": row.device_id,
        "device_name": device.name if device is not None else None,
        "detector_session_id": row.detector_session_id,
        "sequence_number": row.sequence_number,
        "status": status,
        "stored_status": row.status,
        "actionable": status == "active",
        "occurred_at_utc": utc(row.occurred_at_utc).isoformat(),
        "received_at": utc(row.received_at).isoformat(),
        "valid_until": (
            utc(row.valid_until).isoformat() if row.valid_until else None
        ),
        "absolute_valid_until": absolute_valid_until(row.occurred_at_utc).isoformat(),
        "expired_at": utc(row.expired_at).isoformat() if row.expired_at else None,
        "expiry_reason": reason,
        "confidence": row.confidence,
        "template_confidence": row.template_confidence,
        "ocr_confidence": row.ocr_confidence,
        "frame_size": (
            [row.frame_width, row.frame_height]
            if row.frame_width is not None and row.frame_height is not None
            else None
        ),
        "related_match_event_id": row.related_event_id,
        "server_time": now.astimezone(timezone.utc).isoformat(),
    }
