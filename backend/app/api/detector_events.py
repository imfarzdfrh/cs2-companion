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
"""

import json
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from app.api.devices import _check_rate_limit
from app.api.security import current_user, utc
from app.core.config import settings
from app.models.database import Device, MatchEvent, User, db_session
from app.services.detector import tokens as token_service
from app.services.detector.contracts import DetectorEventV1, HeartbeatV1
from app.services.detector.heartbeat import process_heartbeat
from app.services.detector.ingestion import ingest_event
from app.services.detector.lifecycle import (
    effective_status,
    latest_heartbeat_session,
    serialize_match_event,
)
from app.services.detector.retention import expire_stale_alerts

router = APIRouter(tags=["detector-events"])

EVENT_BODY_LIMIT = 16 * 1024
HEARTBEAT_BODY_LIMIT = 4 * 1024
EVENT_RATE_LIMIT = 10  # per device per minute (plan section 3.2)
HEARTBEAT_RATE_LIMIT = 4  # per device per minute (~1 per 15 s)
HISTORY_SCAN_CAP = 1000

event_buckets: dict[str, deque] = defaultdict(deque)
heartbeat_buckets: dict[str, deque] = defaultdict(deque)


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


@router.post("/v1/devices/events", status_code=202)
async def post_device_event(
    request: Request,
    auth=Depends(current_ingestion_device),
    db: DBSession = Depends(db_session),
):
    device, _row = auth
    _check_rate_limit(event_buckets, device.id, EVENT_RATE_LIMIT)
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
    status_code, payload = ingest_event(db, device.id, event, idempotency_key)
    return _with_status(payload, status_code)


def _with_status(payload, status_code):
    # FastAPI would serialize the dict with the route's declared 202;
    # duplicates must return 200, so wrap explicitly.
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=status_code, content=payload)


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
        beat = HeartbeatV1.model_validate(raw)
    except ValidationError:
        raise HTTPException(422, "Invalid heartbeat payload") from None
    return process_heartbeat(db, device.id, beat)


def _owner_alerts(db, user_id, now):
    """All of the owner's found rows with effective statuses, newest
    first. Bounded by HISTORY_SCAN_CAP (documented read bound)."""
    expire_stale_alerts(db, user_id=user_id, now=now)
    db.commit()
    rows = db.scalars(
        select(MatchEvent)
        .where(
            MatchEvent.user_id == user_id,
            MatchEvent.kind == "match_found",
        )
        .order_by(MatchEvent.received_at.desc())
        .limit(HISTORY_SCAN_CAP)
    ).all()
    devices = {
        d.id: d
        for d in db.scalars(
            select(Device).where(Device.user_id == user_id)
        ).all()
    }
    hb_cache = {}
    items = []
    for row in rows:
        if row.device_id not in hb_cache:
            hb_cache[row.device_id] = latest_heartbeat_session(db, row.device_id)
        items.append(
            serialize_match_event(
                row, devices.get(row.device_id), hb_cache[row.device_id], now
            )
        )
    return items


@router.get("/v1/match-alerts/current")
def current_alerts(
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    items = [i for i in _owner_alerts(db, user.id, now) if i["status"] == "active"]
    return {
        "current": items[0] if items else None,
        "active": items,
        "server_time": now.isoformat(),
    }


@router.get("/v1/match-alerts")
def list_alerts(
    status: str = Query("all", pattern="^(all|active|expired)$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1000),
    _enabled=Depends(require_ingestion_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    now = datetime.now(timezone.utc)
    items = _owner_alerts(db, user.id, now)
    if status != "all":
        items = [i for i in items if i["status"] == status]
    total = len(items)
    return {
        "items": items[offset : offset + limit],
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
    expire_stale_alerts(db, user_id=user.id, now=now)
    db.commit()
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
    expire_stale_alerts(db, user_id=user.id, now=now)
    db.commit()
    devices = db.scalars(
        select(Device)
        .where(Device.user_id == user.id)
        .order_by(Device.created_at.desc())
    ).all()
    items = []
    for device in devices:
        latest_hb = latest_heartbeat_session(db, device.id)
        active_id = None
        active_rows = db.scalars(
            select(MatchEvent).where(
                MatchEvent.device_id == device.id,
                MatchEvent.kind == "match_found",
                MatchEvent.status == "active",
            )
        ).all()
        for row in active_rows:
            status, _reason = effective_status(row, device, latest_hb, now)
            if status == "active":
                active_id = row.id
                break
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
                "active_match_event_id": active_id,
            }
        )
    return {"items": items, "server_time": now.isoformat()}
