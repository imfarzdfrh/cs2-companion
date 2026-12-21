"""ELO snapshot recording.

Invariants this module protects:

* At most one snapshot per (user, FACEIT account) per 55-minute interval,
  even when ``/v1/stats`` and the sync worker race each other. The interval
  check alone is a check-then-insert race; the unique ``dedupe_key``
  (user:faceit:interval-bucket) is a database-level backstop for same-bucket
  collisions on both engines.
* A snapshot is only stored for the FACEIT account *currently* linked to the
  user at insertion time. Callers fetch ELO from FACEIT asynchronously; if
  the user unlinks or links a different account while that fetch is in
  flight, the fetched value belongs to the previous account and must be
  discarded, not recorded.
* Snapshots carry the FACEIT account they were observed for, so after an
  account switch the chart only ever shows the current account's history.
  Rows predating migration 0002 have ``faceit_id=NULL`` (owner unknown):
  they are preserved in the database but are never attributed to any
  account, never displayed, and never counted here.

Transaction strategy (link validation + interval check + insertion +
companion writes must be one atomic unit):

* PostgreSQL: the user row is locked (``SELECT ... FOR UPDATE`` with a
  bounded ``lock_timeout``) for the check-and-insert, serializing
  concurrent recorders per user across processes. The lock is released
  explicitly (rollback) on every early-return path instead of being held
  until the caller's session happens to close.
* SQLite: ``record_snapshot`` starts its transaction with an explicit
  ``BEGIN IMMEDIATE`` on a fresh session, taking the database RESERVED
  lock up front. Competing writers (recorders and link changes alike)
  serialize on the busy timeout instead of interleaving between the
  validation reads and the insert, which is what makes unlink/relink and
  adjacent-bucket races impossible rather than merely unlikely. WAL +
  busy timeout remain in place, and transient "database is locked" errors
  (e.g. immediate-timeout engines, or SQLITE_BUSY_SNAPSHOT upgrades) are
  retried briefly. The unique key still guards same-bucket duplicates.

Session contract: pass a session with no uncommitted writes of your own.
Each call ends its transaction (commit or rollback) before returning or
raising. Never share one ORM session across threads; create a fresh
session per concurrent recorder (the API handler offloads recording to a
worker thread with its own session — see ``app.main``).
"""

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.models.database import Snapshot, User

INTERVAL = timedelta(minutes=55)
BUCKET_SECONDS = 3300  # 55 minutes; matches INTERVAL
_MAX_ATTEMPTS = 5
_LOCK_TIMEOUT = "10s"  # PostgreSQL: bound row-lock waits in one transaction


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def bucket_key(user_id, faceit_id, when):
    bucket = int(when.timestamp()) // BUCKET_SECONDS
    return f"{user_id}:{faceit_id}:{bucket}"


def _is_lock_contention(error):
    message = str(error).lower()
    return "locked" in message or "busy" in message


def _dialect_name(db):
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else None


def has_recent_snapshot(db, user_id, faceit_id, when=None):
    """True if an attributed snapshot for this account exists within INTERVAL.

    Only rows explicitly attributed to ``faceit_id`` count. Unattributed
    pre-migration rows (``faceit_id`` NULL) have unknown owners and must
    never block or enable recording for any account.
    """
    now = when or datetime.now(timezone.utc)
    latest = db.scalar(
        select(Snapshot.recorded_at)
        .where(
            Snapshot.user_id == user_id,
            Snapshot.faceit_id == faceit_id,
        )
        .order_by(Snapshot.recorded_at.desc())
        .limit(1)
    )
    return latest is not None and _utc(latest) > now - INTERVAL


def _begin_recording_transaction(db, dialect):
    """Start the atomic recording transaction for the engine in use.

    SQLite: ``BEGIN IMMEDIATE`` *before* any statement of ours, so the
    write lock is held across validation + insert (see module docstring).
    Requires a session without prior uncommitted writes; a session that
    merely autobegan (e.g. after auth reads) is rolled back to its start
    state first — recording never discards committed data, only any
    uncommitted work the caller improperly left pending.

    PostgreSQL: begin (lazily, via the first statement) and bound the row
    lock wait with ``lock_timeout``.
    """
    if dialect == "sqlite":
        if db.in_transaction():
            db.rollback()
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    elif dialect == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{_LOCK_TIMEOUT}'"))


def record_snapshot(db, user_id, faceit_id, elo, when=None, before_commit=None):
    """Record one ELO observation. Returns the Snapshot, or None if skipped.

    Skipped (None) when: elo is not a plain int, no FACEIT account is given,
    the user's currently linked account differs from ``faceit_id`` (unlink or
    relink raced the upstream fetch), a snapshot for this account was
    already recorded within the interval, or a concurrent recorder won the
    bucket.

    ``before_commit`` (optional) is called with the flushed snapshot inside
    the same transaction; its return value, if any, is added before commit.
    This lets callers make related writes (e.g. a sync Notification)
    atomic with the snapshot: either both persist or neither does. On a
    dedupe conflict the transaction is rolled back (nothing persists) and
    None is returned; other exceptions roll back and propagate.

    The transaction is always ended (commit/rollback) before returning, so
    any PostgreSQL row lock or SQLite write lock is released promptly.
    """
    if not faceit_id or not isinstance(elo, int) or isinstance(elo, bool):
        return None
    now = when or datetime.now(timezone.utc)
    dialect = _dialect_name(db)
    for attempt in range(_MAX_ATTEMPTS):
        try:
            _begin_recording_transaction(db, dialect)
            if dialect == "postgresql":
                # Serialize check-and-insert per user across processes.
                db.scalar(
                    select(User.id).where(User.id == user_id).with_for_update()
                )
            row = db.execute(
                select(User.faceit_id).where(User.id == user_id)
            ).first()
            if row is None or row[0] != faceit_id:
                # Explicit rollback ends the transaction and releases any
                # row/write lock now, instead of at session close.
                db.rollback()
                return None
            if has_recent_snapshot(db, user_id, faceit_id, now):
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
