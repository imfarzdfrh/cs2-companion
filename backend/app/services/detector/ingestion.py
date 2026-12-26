"""Phase 02-B M2: device-authenticated detector event ingestion.

One transaction per accepted event writes, atomically: the
``match_events`` row, both ``dedup_keys`` rows, the detector-session
ordering advance, and (for a genuinely new ``match_found`` with
confirmed live presence -- inside the 120 s validity window with a
fresh running heartbeat from its own session; see
``_presence_confirmed``) the in-app ``Notification``. Validation order
(first failure wins, no state change on any 4xx):

0. Device authentication + payload ``device_id`` match (API layer).
1. Exact-replay dedup -- by ``Idempotency-Key``, then by
   ``(device_id, detector_session_id, event_id, kind)``. An exact
   replay returns ``200 duplicate`` even when the event has since
   become stale: retries must be safe at any age inside retention.
   Reusing a key/identity with a *different* payload is ``409``.
2. Clock skew / freshness -- future beyond 60 s: ``422``; ``match_found``
   older than 300 s on arrival: ``409 stale_event``; ``match_expired``
   older than 24 h: ``409 stale_event``.
3. Per-``(device, session)`` sequence ordering (see module notes in
   ``ingest_event``) and monotonic-timestamp ordering.
4. Lifecycle -- active-alert coalescing, orphan expiry, closure.

Concurrency: PostgreSQL row locks (device, then session) serialize
ingestion per device; SQLite ``BEGIN IMMEDIATE`` serializes writers;
partial unique indexes plus idempotent-retry handling resolve races
deterministically (exactly one creator; losers observe the winner's
row and return duplicate/conflict).

``monotonic_timestamp`` is detector-local: it is only ever compared
with other values from the *same* device session (or the found event
it expires), never with server time.
"""

import hashlib
import json
import time as time_module
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as DBSession

from app.api.security import utc
from app.models.database import (
    DedupKey,
    DetectorSession,
    Device,
    MatchEvent,
    Notification,
)
from app.services.detector.contracts import (
    CLOCK_SKEW_FUTURE_SECONDS,
    DEDUP_TTL_SECONDS,
    DETECTION_FRESHNESS_SECONDS,
    EXPIRED_ACCEPTANCE_WINDOW_SECONDS,
    HEARTBEAT_FRESHNESS_SECONDS,
    DetectorEventV1,
)
from app.services.detector.lifecycle import (
    actionable_valid_until,
    effective_status,
    latest_heartbeat_session,
)
from app.services.detector.retention import (
    expire_stale_alerts,
    purge_expired_detector_data,
)
from app.services.detector.transactions import (
    begin_write_transaction,
    is_lock_contention,
)

_MAX_ATTEMPTS = 4


def payload_hash(event: DetectorEventV1) -> str:
    """Canonical SHA-256 over the validated payload (all fields).

    ``occurred_at_utc`` is normalized to UTC first, so the same instant
    expressed with a different offset (``Z`` vs ``+02:00``) hashes
    identically and replays as a duplicate rather than a conflict.
    """
    dumped = event.model_dump(mode="json")
    dumped["occurred_at_utc"] = (
        event.occurred_at_utc.astimezone(timezone.utc).isoformat()
    )
    canonical = json.dumps(dumped, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _event_key_value(session_id: str, kind: str, event_id: str) -> str:
    # Kind is part of the identity: a match_expired legitimately reuses
    # its match_found's event_id, so found/expired dedup keys differ.
    return f"{session_id}:{kind}:{event_id}"


def _result(*, status_code, match_event_id, related_match_event_id,
            duplicate, status_word, now, event, extra=None):
    body = {
        "match_event_id": match_event_id,
        "related_match_event_id": related_match_event_id,
        "duplicate": duplicate,
        "status": status_word,
        "event_type": event.event_type,
        "device_id": event.device_id,
        "detector_session_id": event.detector_session_id,
        "server_time": now.astimezone(timezone.utc).isoformat(),
    }
    if extra:
        body.update(extra)
    return status_code, body


def _add_dedup_keys(db, *, device_id, idempotency_key, session_id, kind, event_id,
                    match_event_id, phash, now):
    expires = now + timedelta(seconds=DEDUP_TTL_SECONDS)
    db.add(DedupKey(
        id=uuid.uuid4().hex, device_id=device_id, key_type="idempotency",
        key_value=idempotency_key, match_event_id=match_event_id,
        payload_hash=phash, created_at=now, expires_at=expires,
    ))
    db.add(DedupKey(
        id=uuid.uuid4().hex, device_id=device_id, key_type="event_id",
        key_value=_event_key_value(session_id, kind, event_id),
        match_event_id=match_event_id, payload_hash=phash,
        created_at=now, expires_at=expires,
    ))


def _find_rows(db, device_id, event_id):
    rows = db.scalars(
        select(MatchEvent).where(
            MatchEvent.device_id == device_id,
            MatchEvent.event_id == event_id,
        )
    ).all()
    return rows


def _pick_found(rows, session_id):
    """The same-session found row for an expiry to close, or None.

    Correlation is deliberately session-scoped: the detector emits
    ``match_expired`` in the session that detected the prompt (its
    shutdown expiry fires in-process before any restart), so a
    cross-session expiry must never close another session's match —
    it is stored as an orphan for audit instead. Event IDs can collide
    across sessions after a restart (counter reset), which makes
    device-wide correlation unsafe.
    """
    for row in rows:
        if row.kind == "match_found" and row.detector_session_id == session_id:
            return row
    return None


def _find_orphan(rows, session_id):
    """Latest same-session orphan expiry for this event_id, or None."""
    orphans = [
        r for r in rows
        if r.kind == "match_expired"
        and r.status == "orphan"
        and r.detector_session_id == session_id
    ]
    if not orphans:
        return None
    orphans.sort(key=lambda r: utc(r.received_at), reverse=True)
    return orphans[0]


def ensure_session(db, device_id, session_id, now, *, dialect,
                   supersede_existing=True):
    """Return ``(session_row, created)``, creating the row when first
    seen. With ``supersede_existing`` the device's previous sessions
    are ended (restart semantics): used by the heartbeat path, where
    a first-seen session is a genuine restart because heartbeats are
    never queued by the client. The ingestion path passes ``False``:
    events ARE queued and flushed late, so first sight via an event
    is not proof of restart and must never end the live session (a
    delayed never-seen event previously ended the active session row,
    bricking its heartbeats with ``409 stale_session``). The row is
    locked on PostgreSQL."""
    stmt = select(DetectorSession).where(
        DetectorSession.device_id == device_id,
        DetectorSession.detector_session_id == session_id,
    )
    if dialect == "postgresql":
        stmt = stmt.with_for_update()
    session = db.scalars(stmt).first()
    if session is not None:
        return session, False
    session = DetectorSession(
        id=uuid.uuid4().hex,
        device_id=device_id,
        detector_session_id=session_id,
        last_sequence_number=0,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(session)
    db.flush()
    if supersede_existing:
        # A new session supersedes earlier ones for this device
        # (restart). (A session first seen late is *not*
        # born-superseded: first-sight order cannot distinguish a
        # restart from delayed traffic. The ingestion path therefore
        # passes supersede_existing=False and instead guards new
        # alerts from non-current sessions against the device's
        # freshest heartbeat.)
        from sqlalchemy import update as sa_update

        db.execute(
            sa_update(DetectorSession)
            .where(
                DetectorSession.device_id == device_id,
                DetectorSession.id != session.id,
                DetectorSession.ended_at.is_(None),
            )
            .values(ended_at=now)
        )
    return session, True


def _register_txn(db, device_id, session_id, now):
    dialect = begin_write_transaction(db)
    try:
        purge_expired_detector_data(db, now=now)
        device = _lock_device(db, device_id, dialect)
        session, _created = ensure_session(
            db, device.id, session_id, now, dialect=dialect,
            supersede_existing=False,
        )
        if session.ended_at is not None:
            # Ended sessions cannot regain control via re-registration;
            # a detector run must use a fresh session id.
            raise HTTPException(409, "stale_session: detector session superseded")
        if session.session_generation is None:
            current_max = db.scalar(
                select(func.max(DetectorSession.session_generation)).where(
                    DetectorSession.device_id == device.id
                )
            )
            session.session_generation = (current_max or 0) + 1
        session.last_seen_at = now
        db.commit()
        return {
            "device_id": device.id,
            "detector_session_id": session_id,
            "session_generation": session.session_generation,
            "server_time": now.astimezone(timezone.utc).isoformat(),
        }
    except HTTPException:
        db.rollback()
        raise


def register_detector_session(db, device_id, session_id, *, now=None):
    """Register a detector session and return its server-issued generation.

    Idempotent per ``(device, detector_session_id)``: an already
    registered session returns its existing generation unchanged; a
    session row previously created by event ingestion (generation NULL)
    is assigned the device's next generation here, so its first
    heartbeat can correctly establish it. Registration alone ends no
    session — establishment (ending predecessors) happens on the first
    accepted heartbeat carrying the current generation. Concurrent
    registrations serialize on the device row lock; unique constraints
    are the backstop with deterministic loser retry.
    """
    now = now or datetime.now(timezone.utc)
    last_error = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return _register_txn(db, device_id, session_id, now)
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
    raise HTTPException(
        409, "concurrent session registration conflict"
    ) from last_error


def _lock_device(db, device_id, dialect):
    stmt = select(Device).where(Device.id == device_id)
    if dialect == "postgresql":
        stmt = stmt.with_for_update()
    device = db.scalars(stmt).first()
    if device is None or device.status != "active":
        # Re-checked under lock: revocation racing ingestion wins here.
        raise HTTPException(401, "Device is not active")
    return device


def _closable(found) -> bool:
    """A found row a detector expiry may still close: stored-active, or
    closed only by the sweep's server_timeout (not yet recorded from
    the detector). Detector-confirmed closures are final."""
    return found.status == "active" or (
        found.status == "expired" and found.expiry_reason == "server_timeout"
    )


def _close_found(db, *, device, event, found, phash, idempotency_key, now):
    occurred = utc(event.occurred_at_utc)
    if occurred < utc(found.occurred_at_utc):
        raise HTTPException(422, "match_expired occurred before match_found")
    if event.monotonic_timestamp < found.monotonic_timestamp:
        raise HTTPException(422, "monotonic_timestamp precedes match_found")
    found.status = "expired"
    found.expired_at = occurred
    found.expiry_reason = event.expiry_reason
    expired_row = _new_event_row(
        device=device, event=event, kind="match_expired", status="expired",
        related_event_id=found.id, phash=phash,
        idempotency_key=idempotency_key, now=now,
        expired_at=occurred, expiry_reason=event.expiry_reason,
    )
    db.add(expired_row)
    _add_dedup_keys(
        db, device_id=device.id, idempotency_key=idempotency_key,
        session_id=event.detector_session_id, kind=event.event_type, event_id=event.event_id,
        match_event_id=found.id, phash=phash, now=now,
    )
    db.commit()
    return _result(
        status_code=202, match_event_id=found.id,
        related_match_event_id=expired_row.id, duplicate=False,
        status_word="accepted", now=now, event=event,
    )


def _new_event_row(*, device, event, kind, status, related_event_id, phash,
                   idempotency_key, now, expired_at=None, expiry_reason=None):
    occurred = utc(event.occurred_at_utc)
    frame = event.frame_size or [None, None]
    return MatchEvent(
        id=uuid.uuid4().hex,
        user_id=device.user_id,
        device_id=device.id,
        kind=kind,
        event_id=event.event_id,
        detector_session_id=event.detector_session_id,
        sequence_number=event.sequence_number,
        occurred_at_utc=occurred,
        monotonic_timestamp=event.monotonic_timestamp,
        confidence=event.confidence,
        template_confidence=event.template_confidence,
        ocr_confidence=event.ocr_confidence,
        frame_width=frame[0],
        frame_height=frame[1],
        schema_version=1,
        expiry_reason=expiry_reason,
        idempotency_key=idempotency_key,
        payload_hash=phash,
        received_at=now,
        status=status,
        valid_until=actionable_valid_until(occurred) if kind == "match_found" else None,
        expired_at=expired_at,
        related_event_id=related_event_id,
        last_seen_at=now,
    )


def _presence_confirmed(latest_hb, event, now) -> bool:
    """F1: may this arrival raise a fresh Match Found notification?

    Requires confirmed live prompt presence at creation time: the
    arrival is inside the 120 s actionable validity window (a
    validity-elapsed arrival is retained as a non-actionable audit
    record only), and the device's latest heartbeat is a *fresh,
    running* beat from the event's own session. Missing, stale,
    paused, or mismatched-session heartbeat evidence never counts as
    confirmed live presence. Historical notifications already sent
    are unaffected; this gate only governs creation.
    """
    if now > actionable_valid_until(event.occurred_at_utc):
        return False
    if latest_hb is None:
        return False
    if latest_hb.detector_session_id != event.detector_session_id:
        return False
    if latest_hb.heartbeat_state != "running":
        return False
    if latest_hb.last_heartbeat_at is None:
        return False
    return (now - utc(latest_hb.last_heartbeat_at)).total_seconds() \
        <= HEARTBEAT_FRESHNESS_SECONDS


def _create_found(db, *, device, event, orphan, phash, idempotency_key, now,
                  session_ended=False):
    if orphan is not None:
        row = _new_event_row(
            device=device, event=event, kind="match_found", status="expired",
            related_event_id=orphan.id, phash=phash,
            idempotency_key=idempotency_key, now=now,
            expired_at=utc(orphan.occurred_at_utc),
            expiry_reason=orphan.expiry_reason,
        )
        db.add(row)
        db.flush()
        _add_dedup_keys(
            db, device_id=device.id, idempotency_key=idempotency_key,
            session_id=event.detector_session_id, kind=event.event_type, event_id=event.event_id,
            match_event_id=row.id, phash=phash, now=now,
        )
        db.commit()
        return _result(
            status_code=202, match_event_id=row.id,
            related_match_event_id=orphan.id, duplicate=False,
            status_word="expired", now=now, event=event,
        )
    # Active-alert guard: a still-valid alert from this device coalesces
    # a further match_found (including a restart re-detection): refresh
    # confidence/last_seen on the existing row, never extend validity,
    # never create a second alert row or notification.
    existing_actives = db.scalars(
        select(MatchEvent).where(
            MatchEvent.device_id == device.id,
            MatchEvent.kind == "match_found",
            MatchEvent.status == "active",
        )
    ).all()
    latest_hb = latest_heartbeat_session(db, device.id)
    for existing in existing_actives:
        status, _reason = effective_status(existing, device, latest_hb, now)
        if status != "active":
            continue
        if event.confidence is not None and (
            existing.confidence is None or event.confidence > existing.confidence
        ):
            existing.confidence = event.confidence
        if event.template_confidence is not None:
            existing.template_confidence = event.template_confidence
        if event.ocr_confidence is not None:
            existing.ocr_confidence = event.ocr_confidence
        existing.last_seen_at = now
        _add_dedup_keys(
            db, device_id=device.id, idempotency_key=idempotency_key,
            session_id=event.detector_session_id, kind=event.event_type, event_id=event.event_id,
            match_event_id=existing.id, phash=phash, now=now,
        )
        db.commit()
        return _result(
            status_code=200, match_event_id=existing.id,
            related_match_event_id=None, duplicate=True,
            status_word="duplicate", now=now, event=event,
            extra={"coalesced": True},
        )
    if session_ended:
        # Stale-session traffic must not create a new alert after a
        # restart superseded this session. (Coalescing into a live
        # alert and recording an already-expired found above remain
        # allowed: neither can resurrect or duplicate an alert.)
        raise HTTPException(409, "stale_session: detector session superseded")
    if (
        latest_hb is not None
        and latest_hb.detector_session_id != event.detector_session_id
        and latest_hb.last_heartbeat_at is not None
        and (now - utc(latest_hb.last_heartbeat_at)).total_seconds()
        <= HEARTBEAT_FRESHNESS_SECONDS
    ):
        # A different session heartbeated freshly (the running detector
        # is that session); this found is delayed pre-restart traffic
        # from a session that was never seen before the restart. A
        # genuine restart sends its own heartbeat first (flush order),
        # which makes its session current and this guard pass.
        raise HTTPException(409, "stale_session: detector session superseded")
    row = _new_event_row(
        device=device, event=event, kind="match_found", status="active",
        related_event_id=None, phash=phash,
        idempotency_key=idempotency_key, now=now,
    )
    db.add(row)
    db.flush()
    if _presence_confirmed(latest_hb, event, now):
        db.add(Notification(
            user_id=device.user_id,
            event_id=f"detector:{row.id}",
            title=f"Match found on {device.name}"[:200],
        ))
    _add_dedup_keys(
        db, device_id=device.id, idempotency_key=idempotency_key,
        session_id=event.detector_session_id, kind=event.event_type, event_id=event.event_id,
        match_event_id=row.id, phash=phash, now=now,
    )
    db.commit()
    return _result(
        status_code=202, match_event_id=row.id,
        related_match_event_id=None, duplicate=False,
        status_word="accepted", now=now, event=event,
    )


def _ingest_txn(db, device_id, event, idempotency_key, now):
    dialect = begin_write_transaction(db)
    try:
        purge_expired_detector_data(db, now=now)
        device = _lock_device(db, device_id, dialect)
        expire_stale_alerts(db, device_id=device.id, now=now)
        phash = payload_hash(event)
        occurred = utc(event.occurred_at_utc)

        # 1. Exact-replay dedup (before freshness/ordering so delayed
        # retries of an accepted event stay safe).
        by_key = db.scalar(
            select(DedupKey).where(
                DedupKey.device_id == device.id,
                DedupKey.key_type == "idempotency",
                DedupKey.key_value == idempotency_key,
            )
        )
        if by_key is not None:
            if by_key.payload_hash != phash:
                raise HTTPException(409, "Idempotency-Key reused with a different payload")
            db.rollback()
            return _result(
                status_code=200, match_event_id=by_key.match_event_id,
                related_match_event_id=None, duplicate=True,
                status_word="duplicate", now=now, event=event,
            )
        rows = _find_rows(db, device.id, event.event_id)
        found_row = _pick_found(rows, event.detector_session_id)
        same_session_found = (
            found_row if found_row is not None
            and found_row.detector_session_id == event.detector_session_id
            else None
        )
        same_session_expired = next(
            (r for r in rows
             if r.kind == "match_expired"
             and r.detector_session_id == event.detector_session_id),
            None,
        )
        if event.event_type == "match_found" and same_session_found is not None:
            if same_session_found.payload_hash != phash:
                raise HTTPException(409, "event_id reused with a different payload")
            # Only the new idempotency key is recorded: the event_id
            # dedup key already exists from the original acceptance.
            db.add(DedupKey(
                id=uuid.uuid4().hex, device_id=device.id, key_type="idempotency",
                key_value=idempotency_key, match_event_id=same_session_found.id,
                payload_hash=phash, created_at=now,
                expires_at=now + timedelta(seconds=DEDUP_TTL_SECONDS),
            ))
            db.commit()
            return _result(
                status_code=200, match_event_id=same_session_found.id,
                related_match_event_id=None, duplicate=True,
                status_word="duplicate", now=now, event=event,
            )
        if event.event_type == "match_expired" and same_session_expired is not None:
            if same_session_expired.payload_hash != phash:
                # A second expiry envelope for a match whose closure is
                # already recorded is a safe duplicate (first closure
                # wins). Payload conflict only matters while the outcome
                # is still open (orphan with no found recorded yet).
                related = (
                    db.get(MatchEvent, same_session_expired.related_event_id)
                    if same_session_expired.related_event_id
                    else None
                )
                if related is None or related.status != "expired":
                    raise HTTPException(409, "event_id reused with a different payload")
            target = same_session_expired.related_event_id or same_session_expired.id
            db.add(DedupKey(
                id=uuid.uuid4().hex, device_id=device.id, key_type="idempotency",
                key_value=idempotency_key, match_event_id=target,
                payload_hash=phash, created_at=now,
                expires_at=now + timedelta(seconds=DEDUP_TTL_SECONDS),
            ))
            db.commit()
            return _result(
                status_code=200, match_event_id=target,
                related_match_event_id=same_session_expired.id, duplicate=True,
                status_word="duplicate", now=now, event=event,
            )

        # 2. Clock skew and freshness (genuinely new events only).
        if (occurred - now).total_seconds() > CLOCK_SKEW_FUTURE_SECONDS:
            raise HTTPException(422, "event timestamp is in the future (clock skew)")
        age = (now - occurred).total_seconds()
        if event.event_type == "match_found" and age > DETECTION_FRESHNESS_SECONDS:
            raise HTTPException(409, "stale_event: match_found older than 300 seconds")
        if event.event_type == "match_expired" and age > EXPIRED_ACCEPTANCE_WINDOW_SECONDS:
            raise HTTPException(409, "stale_event: match_expired older than 24 hours")

        # 3. Per-session ordering. Events may be first sight of a
        # session (queued flush after a restart); they never supersede
        # the live session -- only a heartbeat establishes a session.
        session, _created = ensure_session(
            db, device.id, event.detector_session_id, now, dialect=dialect,
            supersede_existing=False,
        )
        session.last_seen_at = now
        session_ended = session.ended_at is not None
        if (
            event.session_generation is not None
            and session.session_generation is not None
            and event.session_generation != session.session_generation
        ):
            # Claimed generation disagrees with the server-issued one
            # for this session: the envelope cannot be correlated with
            # the registered session identity.
            raise HTTPException(409, "stale_session: session_generation mismatch")
        orphan = _find_orphan(rows, event.detector_session_id)
        last = session.last_sequence_number or 0
        if event.sequence_number < last:
            # Out-of-order exceptions that cannot resurrect or duplicate:
            if event.event_type == "match_expired" and found_row is not None:
                if _closable(found_row):
                    return _close_found(
                        db, device=device, event=event, found=found_row,
                        phash=phash, idempotency_key=idempotency_key, now=now,
                    )
                # Already closed: duplicate expiration is safe.
                db.add(DedupKey(
                    id=uuid.uuid4().hex, device_id=device.id, key_type="idempotency",
                    key_value=idempotency_key, match_event_id=found_row.id,
                    payload_hash=phash, created_at=now,
                    expires_at=now + timedelta(seconds=DEDUP_TTL_SECONDS),
                ))
                db.commit()
                return _result(
                    status_code=200, match_event_id=found_row.id,
                    related_match_event_id=None, duplicate=True,
                    status_word="duplicate", now=now, event=event,
                )
            if event.event_type == "match_found" and orphan is not None:
                return _create_found(
                    db, device=device, event=event, orphan=orphan,
                    phash=phash, idempotency_key=idempotency_key, now=now,
                    session_ended=session_ended,
                )
            raise HTTPException(409, "sequence_out_of_order")
        if event.sequence_number == last:
            raise HTTPException(409, "sequence_conflict")
        if (
            session.last_monotonic_timestamp is not None
            and event.monotonic_timestamp < session.last_monotonic_timestamp
        ):
            raise HTTPException(422, "monotonic_timestamp decreased within session")
        session.last_sequence_number = event.sequence_number
        session.last_monotonic_timestamp = event.monotonic_timestamp

        # 4. Lifecycle.
        if event.event_type == "match_found":
            return _create_found(
                db, device=device, event=event, orphan=orphan,
                phash=phash, idempotency_key=idempotency_key, now=now,
                session_ended=session_ended,
            )
        # match_expired
        if found_row is not None:
            if not _closable(found_row):
                db.add(DedupKey(
                    id=uuid.uuid4().hex, device_id=device.id, key_type="idempotency",
                    key_value=idempotency_key, match_event_id=found_row.id,
                    payload_hash=phash, created_at=now,
                    expires_at=now + timedelta(seconds=DEDUP_TTL_SECONDS),
                ))
                db.commit()
                return _result(
                    status_code=200, match_event_id=found_row.id,
                    related_match_event_id=None, duplicate=True,
                    status_word="duplicate", now=now, event=event,
                )
            return _close_found(
                db, device=device, event=event, found=found_row,
                phash=phash, idempotency_key=idempotency_key, now=now,
            )
        orphan_row = _new_event_row(
            device=device, event=event, kind="match_expired", status="orphan",
            related_event_id=None, phash=phash,
            idempotency_key=idempotency_key, now=now,
            expired_at=occurred, expiry_reason=event.expiry_reason,
        )
        db.add(orphan_row)
        db.flush()
        _add_dedup_keys(
            db, device_id=device.id, idempotency_key=idempotency_key,
            session_id=event.detector_session_id, kind=event.event_type, event_id=event.event_id,
            match_event_id=orphan_row.id, phash=phash, now=now,
        )
        db.commit()
        return _result(
            status_code=202, match_event_id=orphan_row.id,
            related_match_event_id=None, duplicate=False,
            status_word="orphan", now=now, event=event,
        )
    except HTTPException:
        db.rollback()
        raise


def ingest_event(db, device_id, event, idempotency_key, *, now=None):
    """Ingest one validated event. Returns ``(status_code, body)``.

    The caller (API layer) has already authenticated the device token
    and verified the payload ``device_id``; this function re-reads the
    device under lock so revocation racing ingestion is honoured.
    Concurrent duplicates resolve deterministically: exactly one
    creator commits; losers retry into the dedup path.
    """
    now = now or datetime.now(timezone.utc)
    last_error = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            return _ingest_txn(db, device_id, event, idempotency_key, now)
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
    raise HTTPException(409, "concurrent ingestion conflict") from last_error
