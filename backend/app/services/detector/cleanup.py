"""Phase 02-B M1: opportunistic cleanup of expired credentials.

Called from hot paths (challenge creation, refresh) so no worker is
required. Retention (plan §7.2): pairing challenges older than 24 h,
device tokens expired more than 7 days ago, and pending enrollment
tokens past their expiry are removed/cleared. Expiry checks are in
Python where SQLite returns naive datetimes; deletions use strict
``expires_at < cutoff`` comparisons that are safe on both engines.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, update
from sqlalchemy.orm import Session as DBSession

from app.models.database import Device, DevicePairingChallenge, DeviceToken

CHALLENGE_RETENTION = timedelta(hours=24)
TOKEN_RETENTION_AFTER_EXPIRY = timedelta(days=7)


def purge_expired_credentials(db: DBSession, *, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    db.execute(
        delete(DevicePairingChallenge).where(
            DevicePairingChallenge.expires_at < now - CHALLENGE_RETENTION
        )
    )
    db.execute(
        delete(DeviceToken).where(
            DeviceToken.expires_at < now - TOKEN_RETENTION_AFTER_EXPIRY
        )
    )
    db.execute(
        update(Device)
        .where(
            Device.status == "pending",
            Device.enrollment_token_hash.isnot(None),
            Device.enrollment_expires_at.isnot(None),
            Device.enrollment_expires_at < now,
        )
        .values(enrollment_token_hash=None, enrollment_expires_at=None)
    )
    db.commit()
