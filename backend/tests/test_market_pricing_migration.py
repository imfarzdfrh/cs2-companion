"""Alembic 0008 (market provider limiter + pacing) round-trips.

SQLite runs everywhere; PostgreSQL runs when ``SEEDED_PG_DATABASE_URL`` is set
(CI), mirroring the other migration tests. The last test drives the real
``DbMarketLimiter`` against a *migrated* database, which is the check that the
migration and the module's table definitions (column names, primary keys) stay
in sync — the app itself never issues DDL.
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

MARKET_TABLES = {"market_provider_limiter", "market_provider_pacing"}
# Tables 0008 deliberately does NOT create: provider data storage is not
# authorized in this phase, so no schema may imply it exists.
DEFERRED_TABLES = {"market_items", "market_price_snapshots", "market_sales_aggregates"}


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
    return result.stdout


def _tables(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def test_single_alembic_head_is_0008(tmp_path):
    out = _alembic(f"sqlite:///{tmp_path / 'heads.db'}", "heads")
    heads = [line.strip() for line in out.splitlines() if line.strip()]
    assert heads == ["0008 (head)"]


def test_migration_0008_adds_only_limiter_and_pacing(tmp_path):
    db_path = tmp_path / "market.db"
    url = f"sqlite:///{db_path}"

    _alembic(url, "upgrade", "0007")
    before = _tables(db_path)
    assert not (MARKET_TABLES & before)
    assert "inventory_provider_limiter" in before  # sanity: 0007 ran

    _alembic(url, "upgrade", "head")
    after = _tables(db_path)
    assert after == before | MARKET_TABLES
    assert not (DEFERRED_TABLES & after)

    conn = sqlite3.connect(db_path)
    limiter_columns = {row[1] for row in conn.execute("PRAGMA table_info(market_provider_limiter)")}
    pacing_columns = {row[1] for row in conn.execute("PRAGMA table_info(market_provider_pacing)")}
    conn.close()
    assert limiter_columns == {"provider", "window_start", "window_used", "cooldown_until", "strikes"}
    assert pacing_columns == {"provider", "dataset", "next_refresh_at"}

    _alembic(url, "downgrade", "0007")
    assert _tables(db_path) == before
    _alembic(url, "upgrade", "head")
    assert MARKET_TABLES <= _tables(db_path)


def test_migration_0008_from_empty_database_and_back(tmp_path):
    db_path = tmp_path / "empty.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "head")
    tables = _tables(db_path)
    assert MARKET_TABLES <= tables and "users" in tables
    _alembic(url, "downgrade", "base")
    assert not (MARKET_TABLES & _tables(db_path))
    _alembic(url, "upgrade", "head")


def test_limiter_runs_against_the_migrated_schema(tmp_path):
    """The migration's columns must be exactly what the limiter expects."""
    db_path = tmp_path / "runtime.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "head")

    from app.services.pricing.limiter import DbMarketLimiter

    limiter = DbMarketLimiter(url)
    try:
        assert limiter.reserve("catalog", now=1000.0).allowed is True
        assert limiter.reserve("sales", now=1000.0).allowed is True
        assert limiter.reserve("catalog", now=1001.0).reason == "pacing"
        deadline = limiter.start_cooldown(600.0, now=1002.0)
        assert deadline >= 1602.0
        assert limiter.cooldown_remaining(now=1003.0) >= 599
    finally:
        limiter.dispose()

    conn = sqlite3.connect(db_path)
    used = conn.execute(
        "SELECT window_used FROM market_provider_limiter WHERE provider='skinport'"
    ).fetchone()[0]
    conn.close()
    assert used == 2


@pytest.mark.skipif(not PG_URL, reason="SEEDED_PG_DATABASE_URL not set")
def test_migration_0008_postgres_roundtrip():
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.engine import make_url

    dbname = f"cs2marketmig_{uuid.uuid4().hex[:10]}"
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    except Exception:
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")

    url = make_url(PG_URL).set(database=dbname).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        _alembic(url, "upgrade", "0007")
        assert not (MARKET_TABLES & set(inspect(engine).get_table_names()))
        _alembic(url, "upgrade", "head")
        tables = set(inspect(engine).get_table_names())
        assert MARKET_TABLES <= tables
        assert not (DEFERRED_TABLES & tables)

        from app.services.pricing.limiter import DbMarketLimiter

        limiter = DbMarketLimiter(url)
        try:
            assert limiter.reserve("catalog", now=1000.0).allowed
            assert limiter.reserve("catalog", now=1001.0).reason == "pacing"
            assert limiter.reserve("sales", now=1001.0).allowed
        finally:
            limiter.dispose()

        _alembic(url, "downgrade", "0007")
        tables = set(inspect(engine).get_table_names())
        assert not (MARKET_TABLES & tables)
        assert "inventory_provider_limiter" in tables
        _alembic(url, "upgrade", "head")
    finally:
        engine.dispose()
        cleanup = create_engine(
            make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
        )
        with cleanup.begin() as conn:
            try:
                conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
            except Exception:
                conn.execute(text(f'DROP DATABASE "{dbname}"'))
        cleanup.dispose()
