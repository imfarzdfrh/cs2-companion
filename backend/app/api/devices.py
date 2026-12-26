"""Phase 02-B M1 device API: pairing, confirmation, listing, revocation,
refresh, and device identity. All routes return 404 while
``detector_devices_enabled`` is off (default).

Browser-authenticated operations go through the existing ``current_user``
dependency, which enforces the HttpOnly session cookie and CSRF on writes.
Device-authenticated operations use ``current_device``. Pairing claim and
refresh are intentionally unauthenticated transports carrying secrets /
refresh tokens over HTTPS only; raw secrets are never logged.
"""

import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DBSession

from app.api.security import current_user
from app.core.config import settings
from app.models.database import Device, MatchEvent, User, db_session
from app.services.detector import pairing as pairing_service
from app.services.detector import tokens as token_service
from app.services.detector.contracts import CAPTURE_BACKENDS, PLATFORMS

router = APIRouter(tags=["devices"])

# Per-IP buckets for unauthenticated device transports (stricter than the
# global 120/min guard). Keyed by client host only — never by
# X-Forwarded-For, which is client-spoofable.
pairing_buckets: dict[str, deque] = defaultdict(deque)
refresh_buckets: dict[str, deque] = defaultdict(deque)
enrollment_buckets: dict[str, deque] = defaultdict(deque)
PAIRING_IP_LIMIT = 20
REFRESH_IP_LIMIT = 30
ENROLLMENT_IP_LIMIT = 30


def require_devices_enabled():
    if not settings.detector_devices_enabled:
        raise HTTPException(404, "Not found")


def _check_rate_limit(buckets: dict[str, deque], ip: str, limit: int) -> None:
    if len(buckets) > 10000:
        # Evict stale entries first: a clear-all reset would let a
        # high-cardinality attacker (many source IPs) reset every
        # legitimate client's window. Only fall back to clear-all when
        # the map is still oversized after stale eviction.
        now = time.monotonic()
        for key in [k for k, q in buckets.items() if not q or q[-1] < now - 60]:
            del buckets[key]
        if len(buckets) > 10000:
            buckets.clear()
    now = time.monotonic()
    q = buckets[ip]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(
            429, "Rate limit exceeded", headers={"Retry-After": "60"}
        )
    q.append(now)


def _device_public(device: Device) -> dict:
    return {
        "device_id": device.id,
        "name": device.name,
        "platform": device.platform,
        "detector_version": device.detector_version,
        "capture_backend": device.capture_backend,
        "status": device.status,
        "derived_status": token_service.derived_device_status(device),
        "created_at": device.created_at.isoformat(),
        "confirmed_at": (
            device.confirmed_at.isoformat() if device.confirmed_at else None
        ),
        "revoked_at": (
            device.revoked_at.isoformat() if device.revoked_at else None
        ),
        "last_seen_at": (
            device.last_seen_at.isoformat() if device.last_seen_at else None
        ),
        "last_heartbeat_at": (
            device.last_heartbeat_at.isoformat()
            if device.last_heartbeat_at
            else None
        ),
    }


class ChallengeCreate(BaseModel):
    device_name: str | None = Field(default=None, max_length=100)


class ClaimBody(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=36)
    secret: str | None = Field(default=None, max_length=128)
    code: str | None = Field(default=None, max_length=12)
    device_name: str = Field(min_length=1, max_length=100)
    platform: str = Field(pattern="^(windows|linux|macos)$")
    detector_version: str = Field(min_length=1, max_length=32)
    capture_backend: str | None = Field(default=None, max_length=20)

    def model_post_init(self, __context) -> None:
        if (self.secret is None) == (self.code is None):
            raise ValueError("Provide exactly one of secret or code")
        if self.capture_backend is not None and self.capture_backend not in CAPTURE_BACKENDS:
            raise ValueError("Invalid capture_backend")


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=128)


@router.post("/v1/devices/pairing-challenges", status_code=201)
def create_pairing_challenge(
    body: ChallengeCreate,
    _enabled=Depends(require_devices_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    challenge, secret, code = pairing_service.create_challenge(
        db, user.id, body.device_name
    )
    return {
        "challenge_id": challenge.id,
        "qr_payload": pairing_service.qr_payload(challenge.id, secret),
        "typed_code": code,
        "expires_at": challenge.expires_at.isoformat(),
    }


@router.post("/v1/devices/pair", status_code=201)
def pair_device(
    body: ClaimBody,
    request: Request,
    _enabled=Depends(require_devices_enabled),
    db: DBSession = Depends(db_session),
):
    _check_rate_limit(
        pairing_buckets,
        request.client.host if request.client else "unknown",
        PAIRING_IP_LIMIT,
    )
    device, enrollment = pairing_service.claim_device(
        db,
        challenge_id=body.challenge_id,
        secret=body.secret,
        code=body.code,
        device_name=body.device_name,
        platform=body.platform,
        detector_version=body.detector_version,
        capture_backend=body.capture_backend,
    )
    return {
        "device_id": device.id,
        "enrollment_token": enrollment,
        "enrollment_expires_at": device.enrollment_expires_at.isoformat(),
        "poll_interval_seconds": 2,
    }


@router.get("/v1/devices/{device_id}/enrollment-status")
def enrollment_status(
    device_id: str,
    request: Request,
    _enabled=Depends(require_devices_enabled),
    db: DBSession = Depends(db_session),
):
    _check_rate_limit(
        enrollment_buckets,
        request.client.host if request.client else "unknown",
        ENROLLMENT_IP_LIMIT,
    )
    scheme, _, presented = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        raise HTTPException(401, "Invalid enrollment token")
    device, _now = pairing_service.get_enrollment_device(db, presented)
    if device.id != device_id:
        raise HTTPException(404, "Device not found")
    if device.status == "pending":
        return {"device_id": device.id, "status": "pending"}
    # Confirmed. The enrollment token stays valid until its expiry so a
    # lost response can be recovered safely: a re-issue is allowed only
    # while the previously issued enrollment family is unused (no access
    # token has been minted from it); once used, enrollment is closed.
    # First issuance is claimed atomically so concurrent polls cannot
    # mint parallel families; a loser falls into the recovery path.
    now = datetime.now(timezone.utc)
    if device.enrollment_issued_at is None:
        result = db.execute(
            update(Device)
            .where(
                Device.id == device_id,
                Device.enrollment_issued_at.is_(None),
                Device.status == "active",
            )
            .values(enrollment_issued_at=now)
        )
        if result.rowcount == 1:
            db.commit()
            refresh_token, family_id = token_service.issue_refresh_family(db, device)
            device.enrollment_family_id = family_id
            db.commit()
            return {
                "device_id": device.id,
                "status": "confirmed",
                "refresh_token": refresh_token,
            }
        db.rollback()
        device = db.get(Device, device_id)
        if device is None or device.status != "active":
            raise HTTPException(410, "Device revoked")
    if token_service.has_access_token_since(
        db, device.id, device.enrollment_issued_at
    ):
        raise HTTPException(410, "Enrollment already completed")
    if device.enrollment_family_id:
        token_service.revoke_family(db, device.enrollment_family_id)
    device.enrollment_issued_at = datetime.now(timezone.utc)
    db.commit()
    refresh_token, family_id = token_service.issue_refresh_family(db, device)
    device.enrollment_family_id = family_id
    db.commit()
    return {
        "device_id": device.id,
        "status": "confirmed",
        "refresh_token": refresh_token,
    }


@router.get("/v1/devices")
def list_devices(
    _enabled=Depends(require_devices_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    rows = db.scalars(
        select(Device)
        .where(Device.user_id == user.id)
        .order_by(Device.created_at.desc())
    ).all()
    return [_device_public(d) for d in rows]


@router.post("/v1/devices/{device_id}/confirm")
def confirm_device(
    device_id: str,
    _enabled=Depends(require_devices_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    device = db.get(Device, device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(404, "Device not found")
    if device.status == "revoked":
        raise HTTPException(409, "Device revoked")
    if device.status == "active":
        return _device_public(device)
    device.status = "active"
    device.confirmed_at = datetime.now(timezone.utc)
    db.commit()
    return _device_public(device)


@router.delete("/v1/devices/{device_id}")
def revoke_device(
    device_id: str,
    _enabled=Depends(require_devices_enabled),
    user: User = Depends(current_user),
    db: DBSession = Depends(db_session),
):
    device = db.get(Device, device_id)
    if device is None or device.user_id != user.id:
        raise HTTPException(404, "Device not found")
    if device.status != "revoked":
        device.status = "revoked"
        device.revoked_at = datetime.now(timezone.utc)
        device.enrollment_token_hash = None
        device.enrollment_expires_at = None
        # Deleting token rows invalidates previously issued access tokens
        # immediately (no grace period) and blocks any refresh.
        token_service.revoke_device_tokens(db, device.id)
        # M2: revocation expires the device's stored-active alerts in
        # the same transaction (they also read back as expired at read
        # time, so this is persistence, not the only safeguard).
        db.execute(
            update(MatchEvent)
            .where(
                MatchEvent.device_id == device.id,
                MatchEvent.kind == "match_found",
                MatchEvent.status == "active",
            )
            .values(
                status="expired",
                expiry_reason="device_revoked",
                expired_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    return {"ok": True, "device_id": device.id, "status": "revoked"}


@router.post("/v1/devices/refresh")
def refresh_device_tokens(
    body: RefreshBody,
    request: Request,
    _enabled=Depends(require_devices_enabled),
    db: DBSession = Depends(db_session),
):
    _check_rate_limit(
        refresh_buckets,
        request.client.host if request.client else "unknown",
        REFRESH_IP_LIMIT,
    )
    access, refresh = token_service.rotate_refresh(db, body.refresh_token)
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "Bearer",
        "expires_in": token_service.ACCESS_TOKEN_TTL_SECONDS,
    }


@router.get("/v1/devices/me")
def device_me(
    auth=Depends(token_service.current_device),
):
    device, _row = auth
    return _device_public(device)
