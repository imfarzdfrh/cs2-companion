"""Migration tests for 0004 (devices). SQLite runs everywhere;
PostgreSQL runs when SEEDED_PG_DATABASE_URL is set (CI), using an
ephemeral database created from the admin endpoint only.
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


def test_migration_0004_sqlite_roundtrip(tmp_path):
    db_path = tmp_path / "mig.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "0003")
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
        " VALUES (1, '76561198000000000', 'A', '', NULL, '{}', '2026-01-01 00:00:00')"
    )
    conn.commit()
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"devices", "device_tokens", "device_pairing_challenges"} <= tables
    # Existing data preserved.
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    # New tables start empty.
    assert conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 0
    conn.close()

    _alembic(url, "downgrade", "0003")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "devices" not in tables
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "devices" in tables
    conn.close()


@pytest.mark.skipif(not PG_URL, reason="SEEDED_PG_DATABASE_URL not set")
def test_migration_0004_postgres_roundtrip():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    dbname = f"cs2mig_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
        # str(URL) masks the password as ***; render it explicitly so the
        # alembic subprocess can authenticate (same as test_seeded_migration).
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
        assert {"devices", "device_tokens", "device_pairing_challenges"} <= tables
        _alembic(url, "downgrade", "0003")
        with engine.connect() as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
                )
            }
        assert "devices" not in tables
        _alembic(url, "upgrade", "head")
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
