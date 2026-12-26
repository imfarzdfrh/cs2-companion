"""Phase 02-B M1: device token issuance, rotation, and authentication.

Hash-only storage: only SHA-256 digests of tokens are persisted (same
convention as ``sessions``). Plaintext tokens exist only in the single
response that issues them and must never be logged.

Refresh tokens rotate within a ``family_id``. Re-presenting a token
that was already rotated is handled by the reuse grace policy
(``REUSE_GRACE_SECONDS``): a presentation within the grace window is a
concurrent duplicate and does not revoke the family; a presentation
after the window is treated as theft and revokes the whole family.
Security trade-off: delayed reuse detection means a stolen token
re-presented within 30 seconds of its rotation will not immediately
revoke the family — but the stolen token can never mint a credential
in either case (consumed tokens always return 401), and the detector's
legitimate in-flight duplicate does not kill the session. Access
tokens live 15 minutes. A refresh token is usable for at most 30 idle
days and the family dies at most 90 days after its first issuance.

Lost refresh response: the old token is consumed and cannot be used
again; there is no safe re-issue of the replacement (plaintext is never
stored), so the documented recovery is revoke + re-pair. Enrollment
issuance, by contrast, is recoverable (see ``devices.enrollment_status``).
"""

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import delete, update
from sqlalchemy.orm import Session as DBSession

from app.api.security import digest, utc
from app.core.config import settings
from app.models.database import Device, DeviceToken, db_session

ACCESS_TOKEN_TTL_SECONDS = 15 * 60
REFRESH_IDLE_TTL_SECONDS = 30 * 24 * 60 * 60
REFRESH_ABSOLUTE_TTL_SECONDS = 90 * 24 * 60 * 60
# A rotated token re-presented within this window is treated as a
# concurrent duplicate, not theft: the legitimate client may have two
# in-flight refresh requests. Presenting it after the window revokes the
# whole family (reuse detection).
REUSE_GRACE_SECONDS = 30


def _is_recent_rotation(row: DeviceToken, now: datetime) -> bool:
    return (
        row.revoked_at is not None
        and row.replaced_by_hash is not None
        and (now - utc(row.revoked_at)).total_seconds() <= REUSE_GRACE_SECONDS
    )


def has_access_token_since(db: DBSession, device_id: str, since: datetime) -> bool:
    """True if an access token was minted for the device at/after ``since``.

    Used for enrollment recovery: an issued enrollment family counts as
    *used* only once the detector has actually refreshed with it.
    """
    from sqlalchemy import select

    row = db.scalar(
        select(DeviceToken.token_hash)
        .where(
            DeviceToken.device_id == device_id,
            DeviceToken.kind == "access",
            DeviceToken.created_at >= since,
        )
        .limit(1)
    )
    return row is not None


def revoke_family(db: DBSession, family_id: str, *, now: datetime | None = None) -> None:
    """Revoke every live token in a family (enrollment recovery / reuse).

    Family-scoped on purpose: recovery must never revoke refresh tokens
    minted by a subsequent ordinary rotation racing with it.
    """
    now = now or datetime.now(timezone.utc)
    db.execute(
        update(DeviceToken)
        .where(DeviceToken.family_id == family_id, DeviceToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()


def _new_token() -> str:
    return secrets.token_urlsafe(40)


def _store_token(db: DBSession, *, device_id: str, kind: str, family_id: str,
                 absolute_expires_at: datetime, expires_at: datetime) -> tuple[str, DeviceToken]:
    plaintext = _new_token()
    row = DeviceToken(
        token_hash=digest(plaintext),
        device_id=device_id,
        kind=kind,
        family_id=family_id,
        absolute_expires_at=absolute_expires_at,
        expires_at=expires_at,
    )
    db.add(row)
    return plaintext, row


def issue_refresh_family(
    db: DBSession, device: Device, *, now: datetime | None = None
) -> tuple[str, str]:
    """Issue the initial refresh token for a newly confirmed device.

    Returns ``(plaintext, family_id)``. Plaintext is returned once and
    never stored; the caller records ``family_id`` on the device so
    enrollment recovery can revoke exactly this family.
    """
    now = now or datetime.now(timezone.utc)
    family_id = uuid.uuid4().hex
    absolute = now + timedelta(seconds=REFRESH_ABSOLUTE_TTL_SECONDS)
    plaintext, _row = _store_token(
        db,
        device_id=device.id,
        kind="refresh",
        family_id=family_id,
        absolute_expires_at=absolute,
        expires_at=now + timedelta(seconds=REFRESH_IDLE_TTL_SECONDS),
    )
    db.commit()
    return plaintext, family_id


def _revoke_family(db: DBSession, family_id: str, now: datetime) -> None:
    db.execute(
        update(DeviceToken)
        .where(DeviceToken.family_id == family_id, DeviceToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.commit()


def rotate_refresh(db: DBSession, presented: str) -> tuple[str, str]:
    """Rotate a refresh token. Returns ``(access_token, refresh_token)``.

    The conditional UPDATE makes concurrent presentations safe: exactly
    one caller can win. A losing presentation within
    ``REUSE_GRACE_SECONDS`` of the rotation is a concurrent duplicate
    and does NOT revoke the family (the winner's new tokens survive);
    presenting a rotated token after the grace window is treated as
    theft and revokes the whole family.
    """
    if not presented or len(presented) > 256:
        raise HTTPException(401, "Invalid refresh token")
    from app.services.detector.cleanup import purge_expired_credentials

    purge_expired_credentials(db)
    now = datetime.now(timezone.utc)
    row = db.get(DeviceToken, digest(presented))
    if row is None or row.kind != "refresh":
        raise HTTPException(401, "Invalid refresh token")
    if row.revoked_at is not None:
        if _is_recent_rotation(row, now):
            raise HTTPException(401, "Refresh token already rotated")
        if row.replaced_by_hash is not None:
            # Re-presenting a long-rotated token: treat as theft.
            _revoke_family(db, row.family_id, now)
            raise HTTPException(401, "Refresh token reuse detected")
        raise HTTPException(401, "Invalid refresh token")
    if utc(row.expires_at) <= now or utc(row.absolute_expires_at) <= now:
        raise HTTPException(401, "Refresh token expired")
    device = db.get(Device, row.device_id)
    if device is None or device.status != "active":
        # Revoked (or never confirmed) devices cannot obtain access tokens.
        # Revocation deletes token rows, so this is a defensive second gate.
        raise HTTPException(401, "Device is not active")
    absolute = utc(row.absolute_expires_at)
    # Expiry checked in Python above; the conditional UPDATE guards the
    # revoked flag only (SQLite returns naive datetimes).
    result = db.execute(
        update(DeviceToken)
        .where(
            DeviceToken.token_hash == row.token_hash,
            DeviceToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        # Lost a race with another rotation. Within the grace window this
        # is a concurrent duplicate: reject without touching the family.
        fresh = db.get(DeviceToken, digest(presented))
        if fresh is not None and _is_recent_rotation(fresh, now):
            raise HTTPException(401, "Refresh token already rotated")
        _revoke_family(db, row.family_id, now)
        raise HTTPException(401, "Refresh token reuse detected")
    access_plain, access_row = _store_token(
        db,
        device_id=device.id,
        kind="access",
        family_id=row.family_id,
        absolute_expires_at=absolute,
        expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS),
    )
    refresh_plain, refresh_row = _store_token(
        db,
        device_id=device.id,
        kind="refresh",
        family_id=row.family_id,
        absolute_expires_at=absolute,
        expires_at=min(
            now + timedelta(seconds=REFRESH_IDLE_TTL_SECONDS), absolute
        ),
    )
    # Record the replacement on the consumed token (hash only).
    db.execute(
        update(DeviceToken)
        .where(DeviceToken.token_hash == row.token_hash)
        .values(replaced_by_hash=refresh_row.token_hash)
    )
    db.commit()
    return access_plain, refresh_plain


def authenticate_device_token(
    request: Request, db: DBSession
) -> tuple[Device, DeviceToken]:
    """Validate a device access token without any feature-flag check.

    Shared by ``current_device`` (M1, gated on ``detector_devices_enabled``)
    and the M2 ingestion endpoints (gated on
    ``detector_ingestion_enabled``), so both use identical validation.
    Identity is resolved solely from the token hash -> device row; no
    body-supplied identity is ever trusted. Revocation deletes token rows,
    so a previously issued access token is invalidated immediately.
    """
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 256:
        raise HTTPException(401, "Device authentication required")
    row = db.get(DeviceToken, digest(token))
    now = datetime.now(timezone.utc)
    if (
        row is None
        or row.kind != "access"
        or row.revoked_at is not None
        or utc(row.expires_at) <= now
    ):
        raise HTTPException(401, "Invalid device token")
    device = db.get(Device, row.device_id)
    if device is None or device.status != "active":
        raise HTTPException(401, "Device is not active")
    row.last_used_at = now
    device.last_seen_at = now
    db.commit()
    return device, row


def current_device(
    request: Request, db: DBSession = Depends(db_session)
) -> tuple[Device, DeviceToken]:
    """M1 device authentication (``detector_devices_enabled`` gate)."""
    if not settings.detector_devices_enabled:
        raise HTTPException(404, "Not found")
    return authenticate_device_token(request, db)


def derived_device_status(device: Device, *, now: datetime | None = None) -> str:
    """Read-time liveness status; never stored, so it cannot drift."""
    if device.status != "active":
        return device.status  # pending | revoked
    now = now or datetime.now(timezone.utc)
    if device.last_heartbeat_at is None:
        return "offline"
    age = (now - utc(device.last_heartbeat_at)).total_seconds()
    if age < 90:
        return "online"
    if age < 300:
        return "degraded"
    return "offline"


def revoke_device_tokens(db: DBSession, device_id: str) -> None:
    """Delete every token row for a device (immediate invalidation)."""
    db.execute(delete(DeviceToken).where(DeviceToken.device_id == device_id))
