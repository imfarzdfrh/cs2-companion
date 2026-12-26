"""Phase 02-B M2 API: detector event ingestion, heartbeat, and the
owner-scoped match-alert read APIs.

Every route returns ``404`` while ``detector_ingestion_enabled`` is off
(default). Device-authenticated routes additionally require
``detector_devices_enabled`` through the shared M1 token validation:
both flags must be on for ingestion to accept traffic. Read routes use
the existing Steam session (``current_user``).

Event-type resolution: ``match_found`` / ``match_expired`` go to
``POST /v1/devices/events``; ``heartbeat`` is its own event type with
its own endpoint (``POST /v1/devices/heartbeat``) and payload shape
(plan section 5.1). Sending ``event_type: "heartbeat"`` to the events
endpoint is an unsupported event type (``422``).

Rate limiting: exact replays (same ``Idempotency-Key`` and payload
hash already recorded) draw from a separate, generous replay bucket
(120/min/device) instead of the 10/min new-event bucket, so detector
retries after a lost response can never starve a later legitimate
``match_expired`` -- while replay traffic itself stays bounded (each
replay still costs an auth check, advisory peeks, and a locked
transaction). The ingestion transaction re-validates dedup under lock
regardless of the advisory peek.

Sessions: ``POST /v1/devices/sessions`` registers a detector session
and returns its server-issued ``session_generation`` (idempotent per
session). Heartbeats are schema v2: each carries the generation plus
a strictly increasing ``heartbeat_sequence``; retransmissions are
accepted no-ops. Registration happens once at detector startup,
before the first heartbeat.
"""

import json
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession

from app.api.devices import _check_rate_limit
from app.api.security import current_user, utc
from app.core.config import settings
from app.models.database import DedupKey, Device, MatchEvent, User, db_session
from app.services.detector import tokens as token_service
from app.services.detector.contracts import (
    DetectorEventV1,
    HeartbeatV2,
    SessionRegistrationV1,
)
from app.services.detector.heartbeat import process_heartbeat
from app.services.detector.ingestion import (
    ingest_event,
    payload_hash,
    register_detector_session,
)
from app.services.detector.lifecycle import (
    effective_status,
    latest_heartbeat_session,
    serialize_match_event,
)
from app.services.detector.retention import expire_stale_alerts

router = APIRouter(tags=["detector-events"])

EVENT_BODY_LIMIT = 16 * 1024
HEARTBEAT_BODY_LIMIT = 4 * 1024
SESSION_BODY_LIMIT = 1024
EVENT_RATE_LIMIT = 10  # per device per minute (plan section 3.2)
REPLAY_RATE_LIMIT = 120  # exact replays per device per minute (bounded)
HEARTBEAT_RATE_LIMIT = 4  # per device per minute (~1 per 15 s)
SESSION_RATE_LIMIT = 10  # registrations per device per minute

event_buckets: dict[str, deque] = defaultdict(deque)
replay_buckets: dict[str, deque] = defaultdict(deque)
heartbeat_buckets: dict[str, deque] = defaultdict(deque)
session_buckets: dict[str, deque] = defaultdict(deque)


def require_ingestion_enabled():
    if not settings.detector_ingestion_enabled:
        raise HTTPException(404, "Not found")


def current_ingestion_device(request: Request, db: DBSession = Depends(db_session)):
    """M1 bearer validation, additionally gated on ingestion being on."""
    require_ingestion_enabled()
    if not settings.detector_devices_enabled:
        raise HTTPException(404, "Not found")
    return token_service.authenticate_device_token(request, db)


def _parse_json_body(body: bytes, limit: int) -> dict:
    if len(body) > limit:
        raise HTTPException(413, "Payload too large")
    try:
        parsed = json.loads(body)
    except ValueError:
        raise HTTPException(400, "Invalid JSON") from None
    if not isinstance(parsed, dict):
        raise HTTPException(422, "Payload must be a JSON object")
    return parsed


def _normalize_device_id(raw) -> str:
    if not isinstance(raw, str):
        raise HTTPException(422, "Invalid device_id")
    try:
        return uuid.UUID(raw).hex
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(422, "Invalid device_id") from None


def _is_exact_replay(db, device_id, idempotency_key, event) -> bool:
    """Advisory dedup peek for the rate-limit exemption (the ingestion
    transaction re-checks under lock, so a racing peek cannot admit a
    duplicate alert -- at worst it spends or saves one bucket slot)."""
    phash = payload_hash(event)
    existing = db.scalar(
        select(DedupKey).where(
            DedupKey.device_id == device_id,
            DedupKey.key_type == "idempotency",
            DedupKey.key_value == idempotency_key,
        )
    )
    if existing is not None and existing.payload_hash == phash:
        return True
    # Same event identity + payload under a fresh idempotency key is
    # still an exact replay (e.g. response lost before the key was
    # persisted detector-side).
    row = db.scalar(
        select(MatchEvent).where(
            MatchEvent.device_id == device_id,
            MatchEvent.kind == event.event_type,
            MatchEvent.detector_session_id == event.detector_session_id,
            MatchEvent.event_id == event.event_id,
        )
    )
    return row is not None and row.payload_hash == phash


@router.post(
    "/v1/devices/events",
    status_code=202,
    responses={
        200: {"description": "Duplicate: exact replay of an accepted event"},
        202: {"description": "Accepted: new event recorded"},
    },
)
async def post_device_event(
    request: Request,
    auth=Depends(current_ingestion_device),
    db: DBSession = Depends(db_session),
):
    device, _row = auth
    idempotency_key = request.headers.get("idempotency-key", "")
    if not idempotency_key or len(idempotency_key) > 256:
        raise HTTPException(400, "Idempotency-Key header is required")
    body = await request.body()
    raw = _parse_json_body(body, EVENT_BODY_LIMIT)
    # Identity comes from the token; a payload device_id is only a
    # consistency claim. Malformed UUID -> 422, mismatch -> 401.
    if "device_id" in raw:
        if _normalize_device_id(raw["device_id"]) != _normalize_device_id(device.id):
            raise HTTPException(401, "device_id does not match authenticated device")
    try:
        event = DetectorEventV1.model_validate(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid event payload") from None
    if _is_exact_replay(db, device.id, idempotency_key, event):
        _check_rate_limit(replay_buckets, device.id, REPLAY_RATE_LIMIT)
    else:
        _check_rate_limit(event_buckets, device.id, EVENT_RATE_LIMIT)
    status_code, payload = ingest_event(db, device.id, event, idempotency_key)
    return JSONResponse(status_code=status_code, content=payload)


@router.post("/v1/devices/sessions")
async def post_device_session(
    request: Request,
    auth=Depends(current_ingestion_device),
    db: DBSession = Depends(db_session),
):
    """Register a detector session; returns its server-issued generation.

    Idempotent per (device, detector_session_id). Registering an ended
    session is ``409 stale_session`` (ended sessions cannot regain
    control; use a fresh session id per detector run).
    """
    device, _row = auth
    _check_rate_limit(session_buckets, device.id, SESSION_RATE_LIMIT)
    body = await request.body()
    raw = _parse_json_body(body, SESSION_BODY_LIMIT)
    try:
        registration = SessionRegistrationV1.model_validate(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid session registration payload") from None
    return register_detector_session(
        db, device.id, registration.detector_session_id
    )


@router.post("/v1/devices/heartbeat")
async def post_heartbeat(
    request: Request,
    auth=Depends(current_ingestion_device),
    db: DBSession = Depends(db_session),
):
    device, _row = auth
    _check_rate_limit(heartbeat_buckets, device.id, HEARTBEAT_RATE_LIMIT)
    body = await request.body()
    raw = _parse_json_body(body, HEARTBEAT_BODY_LIMIT)
    try:
        beat = HeartbeatV2.model_validate(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid heartbeat payload") from None
    return process_heartbeat(db, device.id, beat)


# ---------------------------------------------------------------- reads
#
# Pagination is exact for every status filter (no scan cap):
#   * ``all``     -- SQL COUNT + SQL OFFSET/LIMIT page.
#   * ``active``  -- stored-active rows only. The sweep on every read
#     persists rows past the 300 s ceiling, so this set stays bounded
#     by the creation rate inside one ceiling window per device.
#   * ``expired`` -- total = all-found count minus the exact active
#     count; pages are collected by a chunked newest-first scan that
#     stops once the page is filled (memory O(page), not O(history)).
# Ordering is deterministic: received_at DESC, id DESC.


def _sweep_user(db, user_id, now):
    expire_stale_alerts(db, user_id=user_id, now=now)
    db.commit()


def _user_devices(db, user_id):
    return {
        d.id: d
        for d in db.scalars(select(Device).where(Device.user_id == user_id)).all()
    }


def _found_query(user_id):
    return (
        select(MatchEvent)
        .where(
            MatchEvent.user_id == user_id,
            MatchEvent.kind == "match_found",
        )
        .order_by(MatchEvent.received_at.desc(), MatchEvent.id.desc())
    )


def _serialize(db, row, devices, hb_cache, now):
    if row.device_id not in hb_cache:
        hb_cache[row.device_id] = latest_heartbeat_session(db, row.device_id)
    return serialize_match_event(
        row, devices.get(row.device_id), hb_cache[row.device_id], now
    )


def _active_rows(db, user_id, now, devices):
    """Effectively-active found rows (newest first) with hb cache."""
    rows = db.scalars(
        _found_query(user_id).where(MatchEvent.status == "active")
    ).all()
    hb_cache = {}
    active = []
    for row in rows:
        if row.device_id not in hb_cache:
            hb_cache[row.device_id] = latest_heartbeat_session(db, row.device_id)
        status, _reason = effective_status(
            row, devices.get(row.device_id), hb_cache[row.device_id], now
        )
        if status == "active":
            active.append(row)
    return active, hb_cache


@router.get("/v1/match-alerts/current")
def current_alerts(
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    _sweep_user(db, user.id, now)
    devices = _user_devices(db, user.id)
    active, hb_cache = _active_rows(db, user.id, now, devices)
    items = [_serialize(db, row, devices, hb_cache, now) for row in active]
    return {
        "current": items[0] if items else None,
        "active": items,
        "server_time": now.isoformat(),
    }


@router.get("/v1/match-alerts")
def list_alerts(
    status: str = Query("all", pattern="^(all|active|expired)$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    _sweep_user(db, user.id, now)
    devices = _user_devices(db, user.id)
    hb_cache: dict = {}
    if status == "active":
        active, hb_cache = _active_rows(db, user.id, now, devices)
        total = len(active)
        items = [
            _serialize(db, row, devices, hb_cache, now)
            for row in active[offset : offset + limit]
        ]
    elif status == "expired":
        active, _hb = _active_rows(db, user.id, now, devices)
        active_ids = {row.id for row in active}
        total_all = db.scalar(
            select(func.count())
            .select_from(MatchEvent)
            .where(
                MatchEvent.user_id == user.id,
                MatchEvent.kind == "match_found",
            )
        )
        total = (total_all or 0) - len(active_ids)
        items = []
        skipped = 0
        fetched = 0
        while len(items) < limit:
            chunk = db.scalars(
                _found_query(user.id).offset(fetched).limit(200)
            ).all()
            if not chunk:
                break
            fetched += len(chunk)
            for row in chunk:
                if row.id in active_ids:
                    continue
                if skipped < offset:
                    skipped += 1
                    continue
                items.append(_serialize(db, row, devices, hb_cache, now))
                if len(items) >= limit:
                    break
    else:  # all
        total = db.scalar(
            select(func.count())
            .select_from(MatchEvent)
            .where(
                MatchEvent.user_id == user.id,
                MatchEvent.kind == "match_found",
            )
        ) or 0
        rows = db.scalars(
            _found_query(user.id).offset(offset).limit(limit)
        ).all()
        items = [_serialize(db, row, devices, hb_cache, now) for row in rows]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "server_time": now.isoformat(),
    }


@router.get("/v1/match-alerts/{match_event_id}")
def get_alert(
    match_event_id: str,
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    _sweep_user(db, user.id, now)
    row = db.get(MatchEvent, match_event_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "Match alert not found")
    device = db.get(Device, row.device_id)
    latest_hb = latest_heartbeat_session(db, row.device_id)
    return serialize_match_event(row, device, latest_hb, now)


@router.get("/v1/devices/presence")
def device_presence(
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    _sweep_user(db, user.id, now)
    devices = _user_devices(db, user.id)
    active, _hb = _active_rows(db, user.id, now, devices)
    active_by_device: dict[str, str] = {}
    for row in active:  # newest first: first active per device wins
        active_by_device.setdefault(row.device_id, row.id)
    rows = db.scalars(
        select(Device)
        .where(Device.user_id == user.id)
        .order_by(Device.created_at.desc())
    ).all()
    items = []
    for device in rows:
        latest_hb = latest_heartbeat_session(db, device.id)
        items.append(
            {
                "device_id": device.id,
                "name": device.name,
                "status": device.status,
                "derived_status": token_service.derived_device_status(
                    device, now=now
                ),
                "last_heartbeat_at": (
                    utc(device.last_heartbeat_at).isoformat()
                    if device.last_heartbeat_at
                    else None
                ),
                "last_seen_at": (
                    utc(device.last_seen_at).isoformat()
                    if device.last_seen_at
                    else None
                ),
                "detector_session_id": (
                    latest_hb.detector_session_id if latest_hb else None
                ),
                "heartbeat_state": (
                    latest_hb.heartbeat_state if latest_hb else None
                ),
                "active_match_event_id": active_by_device.get(device.id),
            }
        )
    return {"items": items, "server_time": now.isoformat()}
