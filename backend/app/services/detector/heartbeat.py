"""Phase 02-B M2: authenticated detector heartbeat / presence.

The detector sends a heartbeat every 30 s (plan section 5.1). Presence
is derived at read time from the server receipt time of the last
accepted heartbeat: ``online`` < 90 s, ``degraded`` 90-300 s, else
``offline`` (see ``tokens.derived_device_status``).

Heartbeat schema v2 ordering / session rules (targeted completion):

* Every beat carries ``heartbeat_sequence``, a strictly increasing
  per-session sequence assigned by the detector, and
  ``session_generation``, the server-issued generation returned by
  session registration (``POST /v1/devices/sessions``). These fields —
  not client promises — distinguish genuine beats from retransmissions
  and genuine restarts from delayed traffic.
* A beat whose sequence is not greater than the last accepted sequence
  for its session is an exact retransmission or out-of-order delivery:
  accepted (``200``) but a no-op. It does not refresh receipt times,
  extend liveness, overwrite snapshots, or close alerts — for running
  *and* paused beats. (Pre-v2, identical paused retransmissions still
  refreshed receipts; the sequence removes that ambiguity: genuine
  paused beats carry fresh sequences and keep refreshing connectivity.)
* Paused connectivity is not detection: paused beats refresh device
  connectivity receipts but record ``heartbeat_state = paused`` (no
  live prompt presence is inferred) and never close alerts.
* ``frames_processed`` regression on a sequence-new beat -> ``409``
  (no state change). Sequence-new beats are ordered truth: they apply
  their snapshot (including frames-less beats) and refresh receipts.
* A session must be registered before heartbeating (row
  ``session_generation`` assigned by the registration endpoint);
  unregistered beats -> ``409 session_not_registered``. A generation
  mismatch -> ``409 stale_session``. A beat from a generation below
  the device's maximum registered generation -> ``409 stale_session``
  (superseded by newer registration), with no receipt update.
* Establishment: the first accepted beat from the device's
  current-generation session ends all predecessor sessions, whether
  this beat created the session row or an earlier event did. Ended
  sessions are rejected everywhere (heartbeat, registration) and can
  never regain control; delayed first-seen traffic (unregistered, or
  an older generation) therefore cannot supersede a newer established
  session.
* Receipt time is always server time; client clocks are never trusted
  for liveness.

A *running* heartbeat whose ``active_event_id`` differs from a stored-
active alert (including ``null``) persists that alert as expired
(``heartbeat_absent``) -- the lost-expiry closure path. Paused heartbeats
update liveness only and never close alerts.
"""

import time as time_module
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as DBSession

from app.models.database import DetectorSession, Device, MatchEvent
from app.services.detector.contracts import HeartbeatV2
from app.services.detector.ingestion import ensure_session
from app.services.detector.retention import (
    expire_stale_alerts,
    purge_expired_detector_data,
)
from app.services.detector.tokens import derived_device_status
from app.services.detector.transactions import (
    begin_write_transaction,
    is_lock_contention,
)

_MAX_ATTEMPTS = 4


def _heartbeat_txn(db, device_id, beat: HeartbeatV2, now):
    dialect = begin_write_transaction(db)
    try:
        purge_expired_detector_data(db, now=now)
        stmt = select(Device).where(Device.id == device_id)
        if dialect == "postgresql":
            stmt = stmt.with_for_update()
        device = db.scalars(stmt).first()
        if device is None or device.status != "active":
            raise HTTPException(401, "Device is not active")

        session, _created = ensure_session(
            db, device.id, beat.detector_session_id, now, dialect=dialect,
            supersede_existing=False,
        )
        if session.ended_at is not None:
            raise HTTPException(409, "stale_session: detector session superseded")
        if session.session_generation is None:
            raise HTTPException(
                409,
                "session_not_registered: register the detector session "
                "before heartbeating",
            )
        if beat.session_generation != session.session_generation:
            raise HTTPException(409, "stale_session: session_generation mismatch")
        max_generation = db.scalar(
            select(func.max(DetectorSession.session_generation)).where(
                DetectorSession.device_id == device.id
            )
        )
        if (
            max_generation is not None
            and session.session_generation < max_generation
        ):
            raise HTTPException(
                409, "stale_session: superseded by newer session registration"
            )

        def _response():
            return {
                "device_id": device.id,
                "detector_session_id": beat.detector_session_id,
                "derived_status": derived_device_status(device, now=now),
                "active_event_id": beat.active_event_id,
                "server_time": now.astimezone(timezone.utc).isoformat(),
            }

        if (
            session.heartbeat_sequence_last is not None
            and beat.heartbeat_sequence <= session.heartbeat_sequence_last
        ):
            # Exact retransmission / out-of-order delivery: accepted,
            # changes nothing (no freshness, snapshot, or closure).
            expire_stale_alerts(db, device_id=device.id, now=now)
            db.commit()
            return _response()
        if (
            beat.frames_processed is not None
            and session.frames_processed_last is not None
            and beat.frames_processed < session.frames_processed_last
        ):
            raise HTTPException(409, "stale_heartbeat: frames_processed regressed")

        session.heartbeat_sequence_last = beat.heartbeat_sequence
        device.last_heartbeat_at = now
        device.last_seen_at = now
        device.detector_version = beat.detector_version
        device.capture_backend = beat.capture_backend
        session.last_seen_at = now
        session.last_heartbeat_at = now
        session.last_active_event_id = beat.active_event_id
        session.heartbeat_state = beat.state
        if beat.frames_processed is not None:
            session.frames_processed_last = beat.frames_processed
        # Establishment: the current-generation session supersedes all
        # predecessors -- including NULL-generation rows created earlier
        # by event ingestion -- whether or not this beat created the row.
        db.execute(
            update(DetectorSession)
            .where(
                DetectorSession.device_id == device.id,
                DetectorSession.id != session.id,
                DetectorSession.ended_at.is_(None),
            )
            .values(ended_at=now)
        )

        expire_stale_alerts(db, device_id=device.id, now=now)
        if beat.state == "running":
            # Lost-expiry path: a running detector reporting a different
            # (or no) active event closes stored-active alerts. Alerts
            # accepted after this heartbeat are unaffected because their
            # received_at is later (and effective status re-checks).
            close_stmt = update(MatchEvent).where(
                MatchEvent.device_id == device.id,
                MatchEvent.kind == "match_found",
                MatchEvent.status == "active",
                MatchEvent.received_at < now,
            )
            if beat.active_event_id is not None:
                close_stmt = close_stmt.where(
                    MatchEvent.event_id != beat.active_event_id
                )
            db.execute(
                close_stmt.values(
                    status="expired",
                    expiry_reason="heartbeat_absent",
                    expired_at=now,
                )
            )
        db.commit()
        return _response()
    except HTTPException:
        db.rollback()
        raise


def process_heartbeat(db, device_id, beat: HeartbeatV2, *, now=None):
    """Accept one heartbeat. Returns the response body dict."""
    now = now or datetime.now(timezone.utc)
    last_error = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return _heartbeat_txn(db, device_id, beat, now)
        except IntegrityError as exc:
            db.rollback()
            last_error = exc
            continue
        except OperationalError as exc:
            db.rollback()
            if not is_lock_contention(exc):
                raise
            last_error = exc
            time_module.sleep(0.02 * (attempt + 1))
            continue
    raise HTTPException(409, "concurrent heartbeat conflict") from last_error
