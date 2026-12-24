"""Phase 02-B M2: authenticated detector heartbeat / presence.

The detector sends a heartbeat every 30 s (plan section 5.1). Presence
is derived at read time from the server receipt time of the last
accepted heartbeat: ``online`` < 90 s, ``degraded`` 90-300 s, else
``offline`` (see ``tokens.derived_device_status``).

Replay/staleness rules:

* ``frames_processed`` is monotonic per ``(device, detector_session)``.
  A heartbeat carrying a *lower* count than the last accepted one is a
  delayed/replayed beat: ``409 stale_heartbeat``, no state change.
* Freshness generation rule (final gate): receipt times advance only
  on a *new generation* -- a ``frames_processed`` higher than the last
  accepted count -- or on a paused beat. An exact retransmission of
  an already-seen generation (equal count, identical snapshot) is
  accepted (``200``) but does **not** refresh receipt times, extend
  liveness, or close alerts: merely arriving again cannot keep a
  disconnected detector online or revive a stale alert. (Its first
  receipt already recorded freshness; a lost-response retry needs no
  second refresh because the next genuine beat advances the counter.)
* Paused exception: a *genuinely paused* detector legitimately emits
  beats whose counter does not advance (`paused` is precisely that
  observation), so paused beats refresh receipts as before. Residual
  ambiguity, accepted explicitly: an exact *paused* retransmission is
  indistinguishable from a genuine paused beat with the fields
  available; it can hold presence ``online`` only with a valid device
  token, and paused beats never close alerts and cannot keep an alert
  actionable past its 120 s validity / 300 s ceiling.
* Receipt time is always server time; client clocks are never trusted
  for liveness.
* A beat from a superseded (ended) session is rejected
  (``409 stale_session``, no state change): delayed pre-restart beats
  must neither extend liveness nor close the new session's alerts.
* Equal ``frames_processed`` with a *different* snapshot
  (``active_event_id``/``state``) between two *running* beats is a
  conflicting replay: ``409``. Paused-involved transitions apply the
  snapshot normally (a pause/resume beat may precede frame advance).
* A beat without ``frames_processed`` carries no ordering evidence:
  once the session has a frames baseline it is accepted but refreshes
  nothing and neither overwrites the snapshot nor closes alerts;
  with no baseline it refreshes only on first sight (running) --
  sustained running freshness requires the counter (the contract
  example includes it; the future client must send it).

Session-establishment ambiguity (documented, enforced safely): a
*first-seen* session is trusted as a restart and supersedes earlier
sessions immediately -- a legitimate restart must establish its
session at once, and a delayed never-seen-session *heartbeat* is
indistinguishable from a restart heartbeat with these fields. The
detector flush contract removes the dangerous half of that ambiguity:
heartbeats are never queued/replayed by the client (only events are,
in the persisted outbox), and on (re)connect the client sends a fresh
heartbeat for its *current* session before flushing events. Delayed
pre-restart *events* from a never-seen session are still rejected
while another session's heartbeat is fresh (ingestion guard), and
traffic from sessions already superseded is rejected outright.

A *running* heartbeat whose ``active_event_id`` differs from a stored-
active alert (including ``null``) persists that alert as expired
(``heartbeat_absent``) -- the lost-expiry closure path. Paused heartbeats
update liveness only and never close alerts.
"""

import time as time_module
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as DBSession

from app.models.database import Device, MatchEvent
from app.services.detector.contracts import HeartbeatV1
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


def _heartbeat_txn(db, device_id, beat, now):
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
            db, device.id, beat.detector_session_id, now, dialect=dialect
        )
        if session.ended_at is not None:
            # Superseded earlier, or born superseded (first seen after a
            # newer session). No liveness or snapshot effect either way.
            raise HTTPException(409, "stale_session: detector session superseded")
        if (
            beat.frames_processed is not None
            and session.frames_processed_last is not None
            and beat.frames_processed < session.frames_processed_last
        ):
            raise HTTPException(409, "stale_heartbeat: frames_processed regressed")
        if (
            beat.frames_processed is not None
            and session.frames_processed_last is not None
            and beat.frames_processed == session.frames_processed_last
            and beat.state == "running"
            and session.heartbeat_state == "running"
            and (
                beat.active_event_id != session.last_active_event_id
                or beat.state != session.heartbeat_state
            )
        ):
            raise HTTPException(
                409, "stale_heartbeat: conflicting replay at same frames_processed"
            )
        # Freshness generation rule (see module docstring): receipts
        # advance only on a new frames generation or a paused beat.
        paused = beat.state == "paused"
        if beat.frames_processed is not None:
            new_generation = (
                session.frames_processed_last is None
                or beat.frames_processed > session.frames_processed_last
            )
            refresh_receipt = paused or new_generation
            apply_snapshot = True
            if new_generation:
                session.frames_processed_last = beat.frames_processed
        elif session.frames_processed_last is not None:
            # Frames-less beat with a baseline: no ordering evidence.
            refresh_receipt = paused
            apply_snapshot = False
        else:
            # Frames-less generation: refresh only on first sight
            # (or always, while paused).
            first_framesless = (
                session.last_heartbeat_at is None
                and session.heartbeat_state is None
            )
            refresh_receipt = paused or first_framesless
            apply_snapshot = True

        device.last_seen_at = now
        device.detector_version = beat.detector_version
        device.capture_backend = beat.capture_backend
        if refresh_receipt:
            device.last_heartbeat_at = now
        session.last_seen_at = now
        if apply_snapshot:
            session.last_active_event_id = beat.active_event_id
            session.heartbeat_state = beat.state
            if refresh_receipt:
                # Snapshot receipt time advances only with freshness-
                # advancing beats; a retransmission must not make an
                # old snapshot look freshly confirmed.
                session.last_heartbeat_at = now

        expire_stale_alerts(db, device_id=device.id, now=now)
        if apply_snapshot and refresh_receipt and beat.state == "running":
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
        return {
            "device_id": device.id,
            "detector_session_id": beat.detector_session_id,
            "derived_status": derived_device_status(device, now=now),
            "active_event_id": beat.active_event_id,
            "server_time": now.astimezone(timezone.utc).isoformat(),
        }
    except HTTPException:
        db.rollback()
        raise


def process_heartbeat(db, device_id, beat: HeartbeatV1, *, now=None):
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
