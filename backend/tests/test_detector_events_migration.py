"""Migration tests for 0005 (detector events). SQLite runs everywhere;
PostgreSQL runs when SEEDED_PG_DATABASE_URL is set (CI), mirroring
test_devices_migration.py. Verifies the single-head chain, data
preservation from 0004, empty-database upgrade, and downgrade/re-upgrade
on disposable databases.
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
    return result.stdout


def test_single_alembic_head_is_0005(tmp_path):
    out = _alembic(f"sqlite:///{tmp_path / 'heads.db'}", "heads")
    heads = [line.strip() for line in out.splitlines() if line.strip()]
    assert heads == ["0005 (head)"]


def test_migration_0005_sqlite_roundtrip_preserves_0004_data(tmp_path):
    db_path = tmp_path / "mig5.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "0004")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
        " VALUES (1, '76561198000000000', 'A', '', NULL, '{}', '2026-01-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO devices(id, user_id, name, platform, detector_version, status, created_at)"
        " VALUES ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 1, 'PC', 'linux', '0.2.0', 'active', '2026-01-01 00:00:00')"
    )
    conn.commit()
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"detector_sessions", "match_events", "dedup_keys"} <= tables
    # Existing 0004 data preserved; new tables start empty.
    assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM match_events").fetchone()[0] == 0
    # Partial unique indexes exist (one found / one expired per identity).
    indexes = {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='match_events'"
        )
    }
    assert {"uq_match_events_found_event", "uq_match_events_expired_event"} <= indexes
    conn.close()

    _alembic(url, "downgrade", "0004")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "match_events" not in tables
    assert "devices" in tables
    assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 1
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "match_events" in tables
    conn.close()


def test_migration_0005_from_empty_database(tmp_path):
    db_path = tmp_path / "empty5.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "devices", "detector_sessions", "match_events", "dedup_keys"} <= tables
    conn.close()
    _alembic(url, "downgrade", "base")
    _alembic(url, "upgrade", "head")


@pytest.mark.skipif(not PG_URL, reason="SEEDED_PG_DATABASE_URL not set")
def test_migration_0005_postgres_roundtrip():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    dbname = f"cs2mig5_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
        url = make_url(PG_URL).set(database=dbname).render_as_string(hide_password=False)
        assert make_url(url).database == dbname
        _alembic(url, "upgrade", "head")
        engine = create_engine(url)
        with engine.connect() as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
                )
            }
        assert {"detector_sessions", "match_events", "dedup_keys"} <= tables
        _alembic(url, "downgrade", "0004")
        with engine.connect() as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
                )
            }
        assert "match_events" not in tables
        assert "devices" in tables
        _alembic(url, "upgrade", "head")
        engine.dispose()
    finally:
        admin.dispose()
        admin2 = create_engine(
            make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
        )
        with admin2.begin() as conn:
            try:
                conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
            except Exception:
                conn.execute(text(f'DROP DATABASE "{dbname}"'))
        admin2.dispose()
