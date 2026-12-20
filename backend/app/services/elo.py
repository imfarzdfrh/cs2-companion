"""ELO snapshot recording.

Invariants this module protects:

* At most one snapshot per (user, FACEIT account) per 55-minute interval,
  even when ``/v1/stats`` and the sync worker race each other. The interval
  check alone is a check-then-insert race; the unique ``dedupe_key``
  (user:faceit:interval-bucket) is the database-level backstop that makes
  concurrent inserts collapse to one row on PostgreSQL and SQLite alike.
* A snapshot is only stored for the FACEIT account *currently* linked to the
  user at insertion time. Callers fetch ELO from FACEIT asynchronously; if
  the user unlinks or links a different account while that fetch is in
  flight, the fetched value belongs to the previous account and must be
  discarded, not recorded.
* Snapshots carry the FACEIT account they were observed for, so after an
  account switch the chart only ever shows the current account's history.

On PostgreSQL the user row is locked (``SELECT ... FOR UPDATE``) for the
check-and-insert, serializing concurrent recorders per user across
processes. SQLite ignores the lock, where the unique key still guarantees
a single row (losers get an IntegrityError and return ``None``).
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.database import Snapshot, User

INTERVAL = timedelta(minutes=55)
BUCKET_SECONDS = 3300  # 55 minutes; matches INTERVAL


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def bucket_key(user_id, faceit_id, when):
    bucket = int(when.timestamp()) // BUCKET_SECONDS
    return f"{user_id}:{faceit_id}:{bucket}"


def has_recent_snapshot(db, user_id, faceit_id, when=None):
    """True if a snapshot for this user+account exists within INTERVAL."""
    now = when or datetime.now(timezone.utc)
    latest = db.scalar(
        select(Snapshot.recorded_at)
        .where(Snapshot.user_id == user_id, Snapshot.faceit_id == faceit_id)
        .order_by(Snapshot.recorded_at.desc())
        .limit(1)
    )
    return latest is not None and _utc(latest) > now - INTERVAL


def record_snapshot(db, user_id, faceit_id, elo, when=None):
    """Record one ELO observation. Returns the Snapshot, or None if skipped.

    Skipped (None) when: elo is not a plain int, no FACEIT account is given,
    the user's currently linked account differs from ``faceit_id`` (unlink or
    relink raced the upstream fetch), a snapshot for this account was already
    recorded within the interval, or a concurrent recorder won the bucket.

    Commits on insert. On a dedupe conflict the transaction is rolled back
    and None is returned; other database errors propagate to the caller.
    """
    if not faceit_id or not isinstance(elo, int) or isinstance(elo, bool):
        return None
    now = when or datetime.now(timezone.utc)
    # Serialize check-and-insert per user on PostgreSQL; no-op lock on SQLite.
    db.scalar(
        select(User.id).where(User.id == user_id).with_for_update()
    )
    current = db.scalar(select(User.faceit_id).where(User.id == user_id))
    if current != faceit_id:
        return None
    if has_recent_snapshot(db, user_id, faceit_id, now):
        return None
    snapshot = Snapshot(
        user_id=user_id,
        faceit_id=faceit_id,
        dedupe_key=bucket_key(user_id, faceit_id, now),
        elo=elo,
        recorded_at=now,
    )
    db.add(snapshot)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return snapshot
