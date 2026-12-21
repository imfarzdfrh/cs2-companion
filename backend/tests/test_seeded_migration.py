"""Seeded migration test: data present at revision 0001 must survive the
0002 upgrade under the honest attribution policy (legacy rows keep
faceit_id=NULL — owner unknown — with values/timestamps preserved; no
account is ever guessed for them, and no legacy-ownership column exists),
and downgrade/upgrade cycles on disposable databases must preserve the
rows on both engines while dropping/restoring attribution metadata.

SQLite runs everywhere (tmp_path). PostgreSQL runs when
SEEDED_PG_DATABASE_URL is set (CI provides it): the URL is used only as
an admin endpoint to create a fresh ephemeral database owned by the
test, which is dropped afterwards — destructive commands never target
the configured database itself.
"""

import os
import sqlite3
import uuid
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
PG_URL = os.environ.get("SEEDED_PG_DATABASE_URL")

# Two timestamps inside the same 55-minute dedupe bucket (the legacy race
# could have produced both).
_BUCKET_START = (
    int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()) // 3300
) * 3300
T1 = datetime.fromtimestamp(_BUCKET_START, tz=timezone.utc)
T2 = T1 + timedelta(minutes=10)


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
        # Only the last lines (the actual exception) — longer messages
        # get truncated by pytest's display, hiding the root cause.
        tail = " | ".join((result.stdout + result.stderr).splitlines()[-3:])
        raise AssertionError(tail)


def test_seeded_sqlite_migration(tmp_path):
    db_path = tmp_path / "seeded.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "0001")

    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
        " VALUES (1, '76561198000000000', 'A', '', 'faceit-a', '{}', '2026-01-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
        " VALUES (2, '76561198000000001', 'B', '', NULL, '{}', '2026-01-01 00:00:00')"
    )
    for elo, moment in ((1000, T1), (1005, T2)):
        conn.execute(
            "INSERT INTO snapshots(user_id, elo, recorded_at) VALUES (1, ?, ?)",
            (elo, moment.strftime("%Y-%m-%d %H:%M:%S")),
        )
    conn.execute(
        "INSERT INTO snapshots(user_id, elo, recorded_at) VALUES (2, 700, ?)",
        (T1.strftime("%Y-%m-%d %H:%M:%S"),),
    )
    conn.commit()
    conn.close()

    _alembic(url, "upgrade", "head")

    conn = sqlite3.connect(db_path)
    user_cols = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    # There is no legacy-ownership mechanism: unattributed history is
    # never assigned to the migration-time linked account (or any other).
    assert "legacy_faceit_id" not in user_cols
    rows = conn.execute(
        "SELECT user_id, faceit_id, dedupe_key, elo, recorded_at"
        " FROM snapshots ORDER BY id"
    ).fetchall()
    # Values and timestamps preserved byte-for-byte; owner stays unknown.
    assert [(r[0], r[3]) for r in rows] == [(1, 1000), (1, 1005), (2, 700)]
    assert all(faceit_id is None for _uid, faceit_id, _k, _e, _t in rows)
    keys = [key for _uid, _fid, key, _e, _t in rows]
    assert keys[0].startswith("1:legacy:")
    assert keys[1].startswith("1:legacy:") and keys[1].endswith(f":dup{2}")
    assert keys[2].startswith("2:legacy:")
    conn.close()

    # Downgrade (disposable test database only) preserves the rows and
    # drops only 0002's attribution metadata; re-upgrading restores the
    # columns — with attribution permanently unknown for legacy rows.
    _alembic(url, "downgrade", "0001")
    conn = sqlite3.connect(db_path)
    assert conn.execute(
        "SELECT elo FROM snapshots ORDER BY id"
    ).fetchall() == [(1000,), (1005,), (700,)]
    snap_cols = [r[1] for r in conn.execute("PRAGMA table_info(snapshots)")]
    assert "faceit_id" not in snap_cols and "dedupe_key" not in snap_cols
    conn.close()
    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    assert conn.execute(
        "SELECT COUNT(*) FROM snapshots WHERE faceit_id IS NOT NULL"
    ).fetchone()[0] == 0
    conn.close()


@pytest.mark.skipif(not PG_URL, reason="SEEDED_PG_DATABASE_URL not set")
def test_seeded_postgres_migration():
    """Seeded migration on a throwaway database created by this test.

    SEEDED_PG_DATABASE_URL serves only as the admin endpoint (its own
    database is never touched beyond CREATE/DROP of a uniquely named
    sibling). Before every destructive step the connected database name
    is verified to be exactly the ephemeral one created above; cleanup
    runs in `finally`. If the account cannot create databases the test
    skips without having modified anything.
    """
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    dbname = f"cs2seed_{uuid.uuid4().hex[:12]}"
    assert dbname.startswith("cs2seed_") and len(dbname) == 20
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    created = False
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
            created = True
            owner = conn.execute(
                text("SELECT datname FROM pg_database WHERE datname = :n"),
                {"n": dbname},
            ).scalar()
        assert owner == dbname  # ownership: exactly our ephemeral database
    except Exception:
        if created:
            with admin.begin() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")

    # NOTE: str(URL) masks the password as *** — render explicitly so the
    # alembic subprocess (which receives this via DATABASE_URL) can auth.
    url = make_url(PG_URL).set(database=dbname).render_as_string(hide_password=False)
    assert make_url(url).database == dbname
    engine = create_engine(url)
    try:
        def assert_current_db():
            with engine.connect() as conn:
                current = conn.execute(
                    text("SELECT current_database()")
                ).scalar()
            assert current == dbname

        _alembic(url, "upgrade", "0001")
        assert_current_db()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
                    " VALUES (1, '76561198000000000', 'A', '', 'faceit-a', '{}', :now)"
                ),
                {"now": T1},
            )
            for elo, moment in ((1000, T1), (1005, T2)):
                conn.execute(
                    text(
                        "INSERT INTO snapshots(user_id, elo, recorded_at)"
                        " VALUES (1, :elo, :when)"
                    ),
                    {"elo": elo, "when": moment},
                )

        _alembic(url, "upgrade", "head")
        assert_current_db()

        with engine.connect() as conn:
            user_cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_name = 'users'"
                    )
                )
            }
            assert "legacy_faceit_id" not in user_cols
            rows = conn.execute(
                text(
                    "SELECT faceit_id, dedupe_key, elo FROM snapshots ORDER BY id"
                )
            ).fetchall()
            assert [r[2] for r in rows] == [1000, 1005]
            assert all(faceit_id is None for faceit_id, _key, _elo in rows)
            assert rows[0][1].startswith("1:legacy:")
            assert rows[1][1].endswith(":dup2")

        # Destructive step: re-verify ownership immediately beforehand.
        assert_current_db()
        _alembic(url, "downgrade", "0001")
        assert_current_db()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM snapshots")).scalar() == 2
        _alembic(url, "upgrade", "head")
    finally:
        engine.dispose()
        with admin.begin() as conn:
            try:
                conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
            except Exception:
                conn.execute(text(f'DROP DATABASE "{dbname}"'))
        admin.dispose()
