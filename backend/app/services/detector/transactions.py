"""Shared write-transaction helpers for detector ingestion (M2).

Mirrors the proven ``app/services/elo.py`` strategy:

* PostgreSQL: ``lock_timeout`` bounds row-lock waits; callers take
  ``SELECT ... FOR UPDATE`` on the device (then session) rows so
  ingestion for one device serializes across processes.
* SQLite: explicit ``BEGIN IMMEDIATE`` on a fresh transaction takes the
  write lock up front, serializing writers on the busy timeout instead
  of interleaving validation reads with inserts. Unique constraints
  remain the backstop on both engines.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session as DBSession

LOCK_TIMEOUT = "10s"


def dialect_name(db: DBSession) -> str | None:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else None


def begin_write_transaction(db: DBSession) -> str | None:
    """Start an atomic write transaction. Returns the dialect name.

    Requires a session without uncommitted writes (auth reads are
    committed by the token dependency); a merely-autobegun session is
    rolled back to its start state first -- never discarding committed
    data on either engine.
    """
    dialect = dialect_name(db)
    if dialect == "sqlite":
        if db.in_transaction():
            db.rollback()
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    elif dialect == "postgresql":
        db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    return dialect


def is_lock_contention(error: Exception) -> bool:
    message = str(error).lower()
    return "locked" in message or "busy" in message
