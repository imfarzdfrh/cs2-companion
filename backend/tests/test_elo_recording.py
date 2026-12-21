"""ELO snapshot invariants: dedupe under concurrency, account attribution.

Behaviour pinned here:
- a snapshot is recorded at most once per (user, FACEIT account) per interval;
- a value fetched for an account that is no longer linked (unlink/relink
  raced the fetch) is discarded, never stored;
- history shown to the user only contains the currently linked account.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app, buckets
from app.models.database import Base, Session, Snapshot, User, db_session, Notification
from app.api.security import digest
from app.services.elo import record_snapshot

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _seed(factory, faceit_id="faceit-a", legacy_faceit_id=None):
    with factory() as db:
        user = User(
            steam_id="76561198000000000",
            nickname="Test",
            faceit_id=faceit_id,
            legacy_faceit_id=legacy_faceit_id,
        )
        db.add(user)
        db.flush()
        db.add(
            Session(
                token_hash=digest("token"),
                user_id=user.id,
                csrf="csrf",
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()
        return user.id


def _memory_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine)


@pytest.mark.asyncio
async def test_record_snapshot_dedupes_and_revalidates_link():
    engine, factory = _memory_factory()
    user_id = _seed(factory)
    with factory() as db:
        first = record_snapshot(db, user_id, "faceit-a", 1000, when=NOW)
        assert first is not None
        assert first.faceit_id == "faceit-a"
        assert first.dedupe_key.startswith(f"{user_id}:faceit-a:")
        # Same interval: no duplicate.
        assert record_snapshot(db, user_id, "faceit-a", 1010, when=NOW) is None
        # bool is not an elo; wrong account is not recorded.
        assert record_snapshot(db, user_id, "faceit-a", True, when=NOW) is None
        assert record_snapshot(db, user_id, "faceit-b", 1000, when=NOW) is None

        # Unlink raced the fetch: even outside the interval, nothing stored.
        user = db.get(User, user_id)
        user.faceit_id = None
        db.commit()
        later = NOW + timedelta(hours=2)
        assert record_snapshot(db, user_id, "faceit-a", 1200, when=later) is None

        # Relinked to another account: its observations record independently.
        user = db.get(User, user_id)
        user.faceit_id = "faceit-b"
        db.commit()
        assert record_snapshot(db, user_id, "faceit-b", 900, when=later) is not None

        rows = db.scalars(select(Snapshot).order_by(Snapshot.id)).all()
        assert [(r.faceit_id, r.elo) for r in rows] == [
            ("faceit-a", 1000),
            ("faceit-b", 900),
        ]
    engine.dispose()


def test_early_returns_release_the_transaction():
    # Lock safety: mismatch/recent early returns must end the transaction
    # (and with it any PostgreSQL row lock) instead of leaving it open
    # until the caller's session closes.
    engine, factory = _memory_factory()
    user_id = _seed(factory)
    with factory() as db:
        assert record_snapshot(db, user_id, "faceit-b", 1000, when=NOW) is None
        assert not db.in_transaction()
        assert record_snapshot(db, user_id, "faceit-a", 1000, when=NOW) is not None
        assert record_snapshot(db, user_id, "faceit-a", 1010, when=NOW) is None
        assert not db.in_transaction()
    engine.dispose()


def test_legacy_rows_count_for_owner_interval_only():
    engine, factory = _memory_factory()
    user_id = _seed(factory, legacy_faceit_id="faceit-a")
    with factory() as db:
        db.add(
            Snapshot(
                user_id=user_id,
                faceit_id=None,
                dedupe_key=f"{user_id}:legacy:1",
                elo=900,
                recorded_at=NOW,
            )
        )
        db.commit()
        # Visible legacy row inside the interval blocks a duplicate point.
        assert record_snapshot(db, user_id, "faceit-a", 1000, when=NOW) is None
        later = NOW + timedelta(hours=2)
        assert record_snapshot(db, user_id, "faceit-a", 1000, when=later) is not None
    engine.dispose()


def test_snapshot_and_notification_are_atomic():
    engine, factory = _memory_factory()
    user_id = _seed(factory)
    with factory() as db:
        def make_notification(snapshot):
            return Notification(
                user_id=user_id,
                event_id=f"sync:{snapshot.id}",
                title="FACEIT statistics synchronized",
            )

        snap = record_snapshot(
            db, user_id, "faceit-a", 1000, when=NOW,
            before_commit=make_notification,
        )
        assert snap is not None
        assert db.scalar(select(Notification).where(Notification.user_id == user_id)) is not None

        # If the companion write fails, the snapshot must not persist.
        def boom(_snapshot):
            raise RuntimeError("notification backend down")

        later = NOW + timedelta(hours=2)
        with pytest.raises(RuntimeError):
            record_snapshot(db, user_id, "faceit-a", 1100, when=later, before_commit=boom)
        rows = db.scalars(select(Snapshot).where(Snapshot.elo == 1100)).all()
        assert rows == []
    engine.dispose()


def test_sqlite_engine_pragmas_support_concurrent_writers():
    from app.core.config import settings
    from app.models import database as database_module

    if not settings.database_url.startswith("sqlite"):
        pytest.skip("SQLite pragmas only apply to the SQLite engine")
    with database_module.engine.connect() as connection:
        busy_timeout = connection.exec_driver_sql("PRAGMA busy_timeout").scalar()
        journal_mode = connection.exec_driver_sql("PRAGMA journal_mode").scalar()
    assert busy_timeout == 30000
    assert journal_mode.lower().startswith("wal")


@pytest.fixture
def api():
    engine, factory = _memory_factory()
    _seed(factory, faceit_id=None)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_account_switch_isolates_snapshot_history(api, monkeypatch):
    from app.services.faceit import players, statistics

    client, factory = api
    holder = {"id": "faceit-a"}
    elos = {"faceit-a": 1111, "faceit-b": 2222}

    async def lookup(_steam_id):
        return {"player_id": holder["id"]}

    async def player(player_id):
        return {
            "nickname": "P",
            "games": {"cs2": {"faceit_elo": elos[player_id], "skill_level": 5}},
        }

    async def stats(_player_id):
        return {
            "source": "faceit", "kd": None, "winRate": None, "hs": None,
            "matches": None, "streak": None, "maps": [],
        }

    monkeypatch.setattr(players, "by_steam", lookup)
    monkeypatch.setattr(players, "player", player)
    monkeypatch.setattr(statistics, "statistics", stats)

    client.cookies.set("cs2_session", "token")
    headers = {"x-csrf-token": "csrf"}
    assert client.post("/v1/accounts/faceit", headers=headers).status_code == 200
    assert client.get("/v1/stats").status_code == 200
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [1111]

    # A pre-migration row (faceit_id NULL) owned by faceit-a is visible
    # while faceit-a is linked...
    with factory() as db:
        user = db.scalar(select(User))
        user.legacy_faceit_id = "faceit-a"
        db.add(
            Snapshot(
                user_id=user.id,
                faceit_id=None,
                dedupe_key="legacy-seed",
                elo=1000,
                recorded_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [1111, 1000]

    # Unlinked: no account to attribute history to.
    assert client.delete(
        "/v1/accounts/faceit", headers=headers
    ).status_code == 200
    assert client.get("/v1/snapshots").json() == []

    # Different account: fresh history, recorded immediately (per-account
    # interval), previous account's rows are not shown.
    holder["id"] = "faceit-b"
    assert client.post("/v1/accounts/faceit", headers=headers).status_code == 200
    assert client.get("/v1/stats").status_code == 200
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [2222]

    # Back to the first account: its earlier row is within the interval, so
    # no duplicate is recorded and only its own history shows — including
    # the legacy row it owns, and excluding faceit-b's row entirely.
    holder["id"] = "faceit-a"
    assert client.post("/v1/accounts/faceit", headers=headers).status_code == 200
    assert client.get("/v1/stats").status_code == 200
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [1111, 1000]

    with factory() as db:
        rows = db.scalars(select(Snapshot).order_by(Snapshot.id)).all()
        assert [(r.faceit_id, r.elo) for r in rows] == [
            ("faceit-a", 1111),
            (None, 1000),
            ("faceit-b", 2222),
        ]


def test_concurrent_stats_requests_record_one_snapshot(tmp_path, monkeypatch):
    from app.services.faceit import players, statistics

    engine = create_engine(
        f"sqlite:///{tmp_path}/elo.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    _seed(factory, faceit_id=None)

    def override():
        with factory() as db:
            yield db

    async def lookup(_steam_id):
        return {"player_id": "faceit-a"}

    async def player(_player_id):
        return {
            "nickname": "P",
            "games": {"cs2": {"faceit_elo": 1450, "skill_level": 6}},
        }

    async def stats(_player_id):
        return {
            "source": "faceit", "kd": None, "winRate": None, "hs": None,
            "matches": None, "streak": None, "maps": [],
        }

    monkeypatch.setattr(players, "by_steam", lookup)
    monkeypatch.setattr(players, "player", player)
    monkeypatch.setattr(statistics, "statistics", stats)
    app.dependency_overrides[db_session] = override
    buckets.clear()
    try:
        with TestClient(app) as client:
            client.cookies.set("cs2_session", "token")
            assert client.post(
                "/v1/accounts/faceit", headers={"x-csrf-token": "csrf"}
            ).status_code == 200

        def fetch_once(_):
            with TestClient(app) as thread_client:
                thread_client.cookies.set("cs2_session", "token")
                return thread_client.get("/v1/stats").status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(fetch_once, range(8)))
        assert statuses == [200] * 8

        with factory() as db:
            rows = db.scalars(select(Snapshot)).all()
            assert len(rows) == 1
            assert rows[0].elo == 1450
            assert rows[0].faceit_id == "faceit-a"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
