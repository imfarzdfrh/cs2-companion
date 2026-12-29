"""Migration 0007 (inventory_provider_limiter) round-trips.

Fresh databases reach the table via ``upgrade head``; existing databases
at 0006 gain it without losing any prior table; downgrade drops only the
limiter table. The app runtime never issues DDL — if this migration has
not run, the limiter fails closed (covered in test_inventory.py).
"""

import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
PG_URL = os.environ.get("SEEDED_PG_DATABASE_URL")


def _alembic(url, *args):
    env = {**os.environ, "DATABASE_URL": url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if result.returncode != 0:
        tail = " | ".join((result.stdout + result.stderr).splitlines()[-3:])
        raise AssertionError(tail)


def _sqlite_tables(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        conn.close()


def test_limiter_migration_fresh_and_existing_sqlite(tmp_path):
    db_path = tmp_path / "limiter.db"
    url = f"sqlite:///{db_path}"

    # Existing database at the previous head: no limiter table yet.
    _alembic(url, "upgrade", "0006")
    before = _sqlite_tables(db_path)
    assert "inventory_provider_limiter" not in before
    assert "users" in before  # sanity: a real pre-existing table

    # 0007 adds only the limiter table; nothing existing is lost. The upgrade
    # target is pinned to this revision so later migrations (0008 adds the
    # market limiter/pacing tables) cannot weaken the assertion.
    _alembic(url, "upgrade", "0007")
    after = _sqlite_tables(db_path)
    assert after == before | {"inventory_provider_limiter"}

    conn = sqlite3.connect(db_path)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(inventory_provider_limiter)")}
    conn.close()
    assert cols == {"id", "day", "used", "cooldown_until", "strikes", "next_pace_at"}

    # The limiter works against the migrated schema without any runtime DDL.
    from datetime import datetime, timezone

    from app.services.steam.provider_limiter import DbProviderLimiter

    moment = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    limiter = DbProviderLimiter(url, date_fn=lambda: moment)
    ok, _, _ = limiter.reserve(1000.0, moment, budget=3)
    assert ok

    # Downgrade drops only the limiter table; re-upgrade restores it.
    _alembic(url, "downgrade", "0006")
    assert _sqlite_tables(db_path) == before
    _alembic(url, "upgrade", "head")
    assert "inventory_provider_limiter" in _sqlite_tables(db_path)
    assert "market_provider_limiter" in _sqlite_tables(db_path)


@pytest.mark.skipif(not PG_URL, reason="SEEDED_PG_DATABASE_URL not set")
def test_limiter_migration_postgres_round_trip():
    """Same round-trip on a throwaway PostgreSQL database (admin URL only
    creates/drops the ephemeral sibling, like the seeded-migration test)."""
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.engine import make_url

    base = PG_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    dbname = f"cs2lim_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(base).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    created = False
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
            created = True
    except Exception:
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")

    url = make_url(base).set(database=dbname).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        _alembic(url, "upgrade", "0006")
        inspector = inspect(engine)
        assert "inventory_provider_limiter" not in inspector.get_table_names()
        _alembic(url, "upgrade", "head")
        inspector = inspect(engine)
        assert "inventory_provider_limiter" in inspector.get_table_names()
        cols = {
            c["name"]
            for c in inspector.get_columns("inventory_provider_limiter")
        }
        assert cols == {"id", "day", "used", "cooldown_until", "strikes", "next_pace_at"}
        _alembic(url, "downgrade", "0006")
        inspector = inspect(engine)
        assert "inventory_provider_limiter" not in inspector.get_table_names()
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        admin.dispose()
