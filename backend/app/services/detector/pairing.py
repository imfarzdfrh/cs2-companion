"""Phase 02-B M1: pairing challenges and claim (atomic, single-use).

Mirrors the Steam ``login_states`` pattern: secrets are stored only as
SHA-256 hashes, compared with ``secrets.compare_digest``, and consumed
with a single conditional UPDATE — exactly one concurrent claim can win.
The QR secret is 256-bit; the typed fallback is a 12-character Crockford
code (~60 bits) bound to the same challenge and burned after 3 failures.
"""

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session as DBSession

from app.api.security import digest, utc
from app.models.database import Device, DevicePairingChallenge

PAIRING_TTL_SECONDS = 5 * 60
ENROLLMENT_TTL_SECONDS = 10 * 60
MAX_FAILED_ATTEMPTS = 3
MAX_CHALLENGES_PER_HOUR = 5
CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O, U


def _typed_code() -> str:
    return "".join(secrets.choice(CROCKFORD_ALPHABET) for _ in range(12))


def create_challenge(
    db: DBSession, user_id: int, device_name: str | None = None
) -> tuple[DevicePairingChallenge, str, str]:
    """Create a challenge. Returns ``(challenge, secret, typed_code)``.

    Plaintext values are returned once and never stored. Supersedes any
    previous unconsumed challenge for the user.
    """
    now = datetime.now(timezone.utc)
    recent = db.scalar(
        select(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.user_id == user_id,
            DevicePairingChallenge.created_at > now - timedelta(hours=1),
        )
        .order_by(DevicePairingChallenge.created_at.desc())
    )
    # Count (not just latest) for the hourly cap.
    count = db.execute(
        select(DevicePairingChallenge.id)
        .where(
            DevicePairingChallenge.user_id == user_id,
            DevicePairingChallenge.created_at > now - timedelta(hours=1),
        )
    ).all()
    if len(count) >= MAX_CHALLENGES_PER_HOUR:
        raise HTTPException(
            429, "Too many pairing challenges", headers={"Retry-After": "3600"}
        )
    del recent
    # Supersede (do not delete, so the hourly cap still counts them):
    # a superseded challenge is indistinguishable from a consumed one.
    db.execute(
        update(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.user_id == user_id,
            DevicePairingChallenge.consumed_at.is_(None),
            DevicePairingChallenge.expires_at > now,
        )
        .values(consumed_at=now)
    )
    secret = secrets.token_urlsafe(32)  # 256 bits
    code = _typed_code()
    challenge = DevicePairingChallenge(
        id=uuid.uuid4().hex,
        user_id=user_id,
        secret_hash=digest(secret),
        code_hash=digest(code),
        device_name=device_name,
        expires_at=now + timedelta(seconds=PAIRING_TTL_SECONDS),
    )
    db.add(challenge)
    db.commit()
    return challenge, secret, code


def qr_payload(challenge_id: str, secret: str) -> str:
    return f"cs2companion://pair?challenge={challenge_id}&secret={secret}"


def claim_device(
    db: DBSession,
    *,
    challenge_id: str,
    secret: str | None,
    code: str | None,
    device_name: str,
    platform: str,
    detector_version: str,
    capture_backend: str | None,
) -> tuple[Device, str]:
    """Atomically consume a challenge and create a pending device.

    Returns ``(device, enrollment_token)``; the enrollment token is
    returned once and stored only as its hash.
    """
    now = datetime.now(timezone.utc)
    challenge = db.get(DevicePairingChallenge, challenge_id)
    if challenge is None:
        raise HTTPException(404, "Pairing challenge not found")
    if challenge.consumed_at is not None or utc(challenge.expires_at) <= now:
        raise HTTPException(410, "Pairing challenge expired or already used")
    stored_hash = digest(secret) if secret is not None else digest(code or "")
    expected = challenge.secret_hash if secret is not None else challenge.code_hash
    if not secrets.compare_digest(expected, stored_hash):
        challenge.failed_attempts += 1
        if challenge.failed_attempts >= MAX_FAILED_ATTEMPTS:
            challenge.consumed_at = now  # burn the challenge
        db.commit()
        raise HTTPException(401, "Invalid pairing code")
    # Atomic single-use consumption: exactly one claim can win.
    # Expiry is checked in Python above (SQLite returns naive datetimes);
    # the conditional UPDATE guards the consumed flag only.
    result = db.execute(
        update(DevicePairingChallenge)
        .where(
            DevicePairingChallenge.id == challenge_id,
            DevicePairingChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(410, "Pairing challenge expired or already used")
    enrollment = secrets.token_urlsafe(32)
    device = Device(
        id=uuid.uuid4().hex,
        user_id=challenge.user_id,
        name=device_name,
        platform=platform,
        detector_version=detector_version,
        capture_backend=capture_backend,
        status="pending",
        enrollment_token_hash=digest(enrollment),
        enrollment_expires_at=now + timedelta(seconds=ENROLLMENT_TTL_SECONDS),
    )
    db.add(device)
    db.flush()
    challenge.claimed_device_id = device.id
    db.commit()
    return device, enrollment


def get_enrollment_device(
    db: DBSession, presented: str
) -> tuple[Device, datetime]:
    """Resolve an enrollment token to its device; 401/410 on failure."""
    if not presented or len(presented) > 256:
        raise HTTPException(401, "Invalid enrollment token")
    device = db.scalar(
        select(Device).where(Device.enrollment_token_hash == digest(presented))
    )
    now = datetime.now(timezone.utc)
    if device is None:
        raise HTTPException(401, "Invalid enrollment token")
    if (
        device.enrollment_expires_at is None
        or utc(device.enrollment_expires_at) <= now
    ):
        raise HTTPException(410, "Enrollment expired")
    if device.status == "revoked":
        raise HTTPException(410, "Device revoked")
    return device, now
