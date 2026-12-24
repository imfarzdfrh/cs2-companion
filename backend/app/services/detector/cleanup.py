"""Phase 02-B M1: opportunistic cleanup of expired credentials.

Called from hot paths (challenge creation, refresh) so no worker is
required. Retention (plan §7.2): pairing challenges older than 24 h,
device tokens expired more than 7 days ago, and pending enrollment
tokens past their expiry are removed/cleared.

Safety invariant: a *consumed* token (``replaced_by_hash`` set) is the
reuse-detection evidence for its family. It is never deleted while any
token in that family is still unexpired — otherwise a replayed stolen
token would be met with a generic 401 instead of a family revocation
while the attacker's successor token is still live. Consumed tokens are
deleted only once their whole family is past the retention cutoff.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, update
from sqlalchemy.orm import Session as DBSession

from app.models.database import Device, DevicePairingChallenge, DeviceToken

CHALLENGE_RETENTION = timedelta(hours=24)
TOKEN_RETENTION_AFTER_EXPIRY = timedelta(days=7)


def purge_expired_credentials(db: DBSession, *, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    cutoff = now - TOKEN_RETENTION_AFTER_EXPIRY
    db.execute(
        delete(DevicePairingChallenge).where(
            DevicePairingChallenge.expires_at < now - CHALLENGE_RETENTION
        )
    )
    # Never-consumed tokens past retention: no reuse-detection value.
    db.execute(
        delete(DeviceToken).where(
            DeviceToken.revoked_at.is_(None),
            DeviceToken.expires_at < cutoff,
        )
    )
    # Consumed tokens past retention, but only when no token in their
    # family is still within retention (family is fully dead).
    db.execute(
        delete(DeviceToken)
        .where(
            DeviceToken.replaced_by_hash.isnot(None),
            DeviceToken.expires_at < cutoff,
            DeviceToken.family_id.not_in(
                _live_family_ids(cutoff)
            ),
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


def _live_family_ids(cutoff: datetime):
    """Subquery: families with at least one token within retention."""
    from sqlalchemy import select

    return select(DeviceToken.family_id).where(DeviceToken.expires_at >= cutoff)
