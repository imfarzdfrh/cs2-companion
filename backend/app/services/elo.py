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
  Rows predating migration 0002 have ``faceit_id=NULL``; their effective
  owner is ``users.legacy_faceit_id`` captured at migration time, and they
  only count for (interval checks and display) while that account is the
  linked one. Attribution is never guessed per row after the fact.

On PostgreSQL the user row is locked (``SELECT ... FOR UPDATE``) for the
check-and-insert, serializing concurrent recorders per user across
processes. The lock is released explicitly (rollback) on every early-return
path instead of being held until the caller's session happens to close.
SQLite ignores the lock, where WAL + a busy timeout serialize writers and
the unique key still guarantees a single row; transient "database is
locked" errors are retried briefly.
"""

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.models.database import Snapshot, User

INTERVAL = timedelta(minutes=55)
BUCKET_SECONDS = 3300  # 55 minutes; matches INTERVAL
_MAX_ATTEMPTS = 3


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def bucket_key(user_id, faceit_id, when):
    bucket = int(when.timestamp()) // BUCKET_SECONDS
    return f"{user_id}:{faceit_id}:{bucket}"


def _is_lock_contention(error):
    message = str(error).lower()
    return "locked" in message or "busy" in message


def has_recent_snapshot(db, user_id, faceit_id, when=None, legacy_owner=None):
    """True if a snapshot visible to this account exists within INTERVAL.

    Visible rows are those attributed to ``faceit_id`` plus, while
    ``legacy_owner == faceit_id``, pre-migration rows (``faceit_id`` NULL).
    """
    now = when or datetime.now(timezone.utc)
    conditions = [Snapshot.faceit_id == faceit_id]
    if legacy_owner is not None and legacy_owner == faceit_id:
        conditions.append(Snapshot.faceit_id.is_(None))
    latest = db.scalar(
        select(Snapshot.recorded_at)
        .where(Snapshot.user_id == user_id, or_(*conditions))
        .order_by(Snapshot.recorded_at.desc())
        .limit(1)
    )
    return latest is not None and _utc(latest) > now - INTERVAL


def record_snapshot(db, user_id, faceit_id, elo, when=None, before_commit=None):
    """Record one ELO observation. Returns the Snapshot, or None if skipped.

    Skipped (None) when: elo is not a plain int, no FACEIT account is given,
    the user's currently linked account differs from ``faceit_id`` (unlink or
    relink raced the upstream fetch), a snapshot visible to this account was
    already recorded within the interval, or a concurrent recorder won the
    bucket.

    ``before_commit`` (optional) is called with the flushed snapshot inside
    the same transaction; its return value, if any, is added before commit.
    This lets callers make related writes (e.g. a sync Notification)
    atomic with the snapshot: either both persist or neither does. On a
    dedupe conflict the transaction is rolled back (nothing persists) and
    None is returned; other exceptions roll back and propagate.
    """
    if not faceit_id or not isinstance(elo, int) or isinstance(elo, bool):
        return None
    now = when or datetime.now(timezone.utc)
    for attempt in range(_MAX_ATTEMPTS):
        try:
            # Serialize check-and-insert per user on PostgreSQL; no-op lock
            # on SQLite, where WAL/busy-timeout + the unique key apply.
            db.scalar(
                select(User.id).where(User.id == user_id).with_for_update()
            )
            row = db.execute(
                select(User.faceit_id, User.legacy_faceit_id).where(
                    User.id == user_id
                )
            ).first()
            if row is None or row[0] != faceit_id:
                # Explicit rollback ends the transaction and releases the
                # row lock now, instead of at session close.
                db.rollback()
                return None
            if has_recent_snapshot(
                db, user_id, faceit_id, now, legacy_owner=row[1]
            ):
                db.rollback()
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
                db.flush()
                if before_commit is not None:
                    extra = before_commit(snapshot)
                    if extra is not None:
                        db.add(extra)
                db.commit()
            except IntegrityError:
                db.rollback()
                return None
            except BaseException:
                db.rollback()
                raise
            return snapshot
        except OperationalError as error:
            db.rollback()
            if attempt < _MAX_ATTEMPTS - 1 and _is_lock_contention(error):
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
