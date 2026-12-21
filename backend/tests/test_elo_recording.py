"""ELO snapshot invariants: dedupe under concurrency, account attribution.

Behaviour pinned here:
- a snapshot is recorded at most once per (user, FACEIT account) per interval;
- a value fetched for an account that is no longer linked (unlink/relink
  raced the fetch) is discarded, never stored — including when the link
  change commits while the recorder is waiting on the database lock;
- history shown to the user only contains rows explicitly attributed to
  the currently linked account; unattributed pre-migration rows
  (faceit_id=NULL) are preserved in the database but never shown for, or
  counted against, any account;
- concurrent API-style and worker-style recording collapse to one snapshot
  (and at most its one companion notification), on SQLite with real
  threads/connections and on PostgreSQL when PG_TEST_DATABASE_URL is set.

The SQLite tests use file-backed databases with independent connections
per thread and synchronization barriers/events, so the races are exercised
deterministically rather than by timing luck.
"""

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app, buckets
from app.models.database import Base, Session, Snapshot, User, db_session, Notification
from app.api.security import digest
from app.services.elo import record_snapshot

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
PG_URL = os.environ.get("PG_TEST_DATABASE_URL")


def _seed(factory, faceit_id="faceit-a"):
    with factory() as db:
        user = User(
            steam_id="76561198000000000",
            nickname="Test",
            faceit_id=faceit_id,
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


def _file_factory(tmp_path, name="elo.db", timeout=30):
    engine = create_engine(
        f"sqlite:///{tmp_path / name}",
        connect_args={"check_same_thread": False, "timeout": timeout},
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(engine)


def _snapshots(factory):
    with factory() as db:
        return [
            (r.faceit_id, r.elo)
            for r in db.scalars(select(Snapshot).order_by(Snapshot.id)).all()
        ]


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


def test_unattributed_rows_never_count_or_block():
    # Pre-migration rows have faceit_id=NULL (owner unknown). They must
    # never be attributed to the currently linked account — not for display
    # and not for interval checks — even when that account was linked
    # before a migration: it may have been linked only after the rows were
    # recorded, under a previous account.
    engine, factory = _memory_factory()
    user_id = _seed(factory)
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
        # The unattributed row does not block recording for the linked
        # account: interval checks only count attributed rows.
        assert record_snapshot(db, user_id, "faceit-a", 1000, when=NOW) is not None
        rows = db.scalars(select(Snapshot).order_by(Snapshot.id)).all()
        assert [(r.faceit_id, r.elo) for r in rows] == [(None, 900), ("faceit-a", 1000)]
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


def _link_changer(factory, user_id, new_faceit_id, started, done):
    started.set()
    with factory() as db:
        user = db.get(User, user_id)
        user.faceit_id = new_faceit_id
        db.commit()
    done.set()


def test_unlink_during_recording_is_serialized(tmp_path):
    # The recorder holds the SQLite write lock (BEGIN IMMEDIATE) across
    # validation+insert; an unlink starting mid-recording must wait, then
    # apply *after* the snapshot linearized. The snapshot therefore exists
    # (link was still valid at its linearization point), the unlink lands,
    # and no later attempt for the old account records anything.
    engine, factory = _file_factory(tmp_path)
    user_id = _seed(factory)
    inside = threading.Event()
    release = threading.Event()
    outcome = {}

    def pause_inside_transaction(_snapshot):
        inside.set()
        assert release.wait(timeout=15)

    def record():
        with factory() as db:
            outcome["snapshot"] = record_snapshot(
                db, user_id, "faceit-a", 1000, when=NOW,
                before_commit=pause_inside_transaction,
            )

    recorder = threading.Thread(target=record)
    recorder.start()
    assert inside.wait(timeout=10)

    unlink_started, unlink_done = threading.Event(), threading.Event()
    unlinker = threading.Thread(
        target=_link_changer,
        args=(factory, user_id, None, unlink_started, unlink_done),
    )
    unlinker.start()
    assert unlink_started.wait(timeout=10)
    # Unlink cannot commit while the recording transaction is open.
    assert not unlink_done.wait(timeout=0.7)
    release.set()
    recorder.join(timeout=15)
    unlinker.join(timeout=15)
    assert not recorder.is_alive() and not unlinker.is_alive()
    assert outcome["snapshot"] is not None
    assert _snapshots(factory) == [("faceit-a", 1000)]
    with factory() as db:
        assert db.get(User, user_id).faceit_id is None
        later = NOW + timedelta(hours=2)
        assert record_snapshot(db, user_id, "faceit-a", 1100, when=later) is None
    engine.dispose()


def test_relink_during_recording_is_serialized(tmp_path):
    # Same serialization for account replacement: the in-flight recording
    # for the old account linearizes first; afterwards the old account is
    # rejected and the new account records independently.
    engine, factory = _file_factory(tmp_path)
    user_id = _seed(factory)
    inside, release = threading.Event(), threading.Event()

    def pause_inside_transaction(_snapshot):
        inside.set()
        assert release.wait(timeout=15)

    def record():
        with factory() as db:
            record_snapshot(
                db, user_id, "faceit-a", 1000, when=NOW,
                before_commit=pause_inside_transaction,
            )

    recorder = threading.Thread(target=record)
    recorder.start()
    assert inside.wait(timeout=10)
    started, done = threading.Event(), threading.Event()
    relinker = threading.Thread(
        target=_link_changer,
        args=(factory, user_id, "faceit-b", started, done),
    )
    relinker.start()
    assert started.wait(timeout=10)
    assert not done.wait(timeout=0.7)
    release.set()
    recorder.join(timeout=15)
    relinker.join(timeout=15)
    assert _snapshots(factory) == [("faceit-a", 1000)]
    with factory() as db:
        later = NOW + timedelta(hours=2)
        assert record_snapshot(db, user_id, "faceit-a", 1100, when=later) is None
        assert record_snapshot(db, user_id, "faceit-b", 900, when=later) is not None
    assert _snapshots(factory) == [("faceit-a", 1000), ("faceit-b", 900)]
    engine.dispose()


def test_adjacent_bucket_race_records_once(tmp_path):
    # Regression: two recordings one second apart across a dedupe-bucket
    # boundary have different dedupe_keys, so the unique constraint cannot
    # save them — only the atomic check-then-insert can. Both threads are
    # released by a barrier so their transactions genuinely overlap.
    engine, factory = _file_factory(tmp_path)
    user_id = _seed(factory)
    boundary_ts = (int(NOW.timestamp()) // 3300 + 1) * 3300
    t_before = datetime.fromtimestamp(boundary_ts - 1, tz=timezone.utc)
    t_after = datetime.fromtimestamp(boundary_ts + 1, tz=timezone.utc)
    barrier = threading.Barrier(2)
    results = {}

    def record(name, when, elo):
        barrier.wait(timeout=10)
        with factory() as db:
            results[name] = record_snapshot(db, user_id, "faceit-a", elo, when=when)

    threads = [
        threading.Thread(target=record, args=("before", t_before, 1000)),
        threading.Thread(target=record, args=("after", t_after, 1005)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    rows = _snapshots(factory)
    assert len(rows) == 1
    assert sum(1 for result in results.values() if result is not None) == 1
    engine.dispose()


def test_api_and_worker_recording_collapse_to_one(tmp_path):
    # One API-style recording (no companion write) and one worker-style
    # recording (with atomic notification) released simultaneously:
    # exactly one snapshot, and a notification only if it belongs to that
    # snapshot.
    engine, factory = _file_factory(tmp_path)
    user_id = _seed(factory)
    barrier = threading.Barrier(2)

    def notify(snapshot):
        return Notification(
            user_id=user_id,
            event_id=f"sync:{snapshot.id}",
            title="FACEIT statistics synchronized",
        )

    def worker_style():
        barrier.wait(timeout=10)
        with factory() as db:
            record_snapshot(db, user_id, "faceit-a", 1000, when=NOW, before_commit=notify)

    def api_style():
        barrier.wait(timeout=10)
        with factory() as db:
            record_snapshot(db, user_id, "faceit-a", 1000, when=NOW)

    threads = [threading.Thread(target=worker_style), threading.Thread(target=api_style)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()

    with factory() as db:
        snapshots = db.scalars(select(Snapshot)).all()
        notifications = db.scalars(select(Notification)).all()
    assert len(snapshots) == 1
    assert len(notifications) <= 1
    if notifications:
        assert notifications[0].event_id == f"sync:{snapshots[0].id}"
    engine.dispose()


def test_recording_retries_after_lock_contention(tmp_path):
    # With a zero busy-timeout, a competing BEGIN IMMEDIATE holder makes
    # the recorder fail immediately; record_snapshot must retry (bounded)
    # and succeed once the holder releases instead of giving up.
    engine, factory = _file_factory(tmp_path, timeout=30)
    user_id = _seed(factory)
    impatient, _ = _file_factory(tmp_path, name="elo.db", timeout=0)
    impatient_factory = sessionmaker(impatient)
    locked, release = threading.Event(), threading.Event()

    def hold_lock():
        with engine.connect() as raw:
            raw.exec_driver_sql("BEGIN IMMEDIATE")
            locked.set()
            assert release.wait(timeout=15)
            raw.rollback()

    holder = threading.Thread(target=hold_lock)
    holder.start()
    assert locked.wait(timeout=10)
    outcome = {}

    def record():
        with impatient_factory() as db:
            outcome["snapshot"] = record_snapshot(db, user_id, "faceit-a", 1000, when=NOW)

    recorder = threading.Thread(target=record)
    recorder.start()
    # Let several immediate-contention attempts fail, then release.
    released = threading.Event()

    def releaser():
        threading.Event().wait(timeout=0.45)
        release.set()
        released.set()

    threading.Thread(target=releaser).start()
    recorder.join(timeout=15)
    holder.join(timeout=15)
    assert not recorder.is_alive() and not holder.is_alive()
    assert outcome.get("snapshot") is not None
    assert _snapshots(factory) == [("faceit-a", 1000)]
    impatient.dispose()
    engine.dispose()


@pytest.fixture
def api(tmp_path, monkeypatch):
    engine, factory = _file_factory(tmp_path, name="api.db")
    _seed(factory, faceit_id=None)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    # /v1/stats records via a worker-thread session from SessionLocal.
    monkeypatch.setattr("app.main.SessionLocal", factory)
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

    # A pre-migration row (faceit_id NULL, owner unknown) is preserved in
    # the database but never attributed: it must not appear in faceit-a's
    # chart even though faceit-a is linked right now (the row may predate
    # this link entirely).
    with factory() as db:
        db.add(
            Snapshot(
                user_id=db.scalar(select(User)).id,
                faceit_id=None,
                dedupe_key="legacy-seed",
                elo=1000,
                recorded_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [1111]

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

    # Back to the first account: its earlier attributed row is within the
    # interval, so no duplicate is recorded and only its own history shows
    # — still excluding both the unattributed row and faceit-b's row.
    holder["id"] = "faceit-a"
    assert client.post("/v1/accounts/faceit", headers=headers).status_code == 200
    assert client.get("/v1/stats").status_code == 200
    assert [s["elo"] for s in client.get("/v1/snapshots").json()] == [1111]

    with factory() as db:
        rows = db.scalars(select(Snapshot).order_by(Snapshot.id)).all()
        assert [(r.faceit_id, r.elo) for r in rows] == [
            ("faceit-a", 1111),
            (None, 1000),
            ("faceit-b", 2222),
        ]


def test_concurrent_stats_requests_record_one_snapshot(tmp_path, monkeypatch):
    from app.services.faceit import players, statistics

    engine, factory = _file_factory(tmp_path)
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
    monkeypatch.setattr("app.main.SessionLocal", factory)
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


@pytest.fixture
def pg_factory():
    """Ephemeral PostgreSQL database for real concurrency tests.

    Creates a throwaway database next to PG_TEST_DATABASE_URL and drops it
    afterwards; skips (never fails) when the variable is unset or the
    account cannot create databases. CI provides the variable.
    """
    if not PG_URL:
        pytest.skip("PG_TEST_DATABASE_URL not set")
    from sqlalchemy.engine import make_url

    dbname = f"cs2test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(PG_URL).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    except Exception:
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")
    engine = create_engine(make_url(PG_URL).set(database=dbname))
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    yield factory, engine
    engine.dispose()
    with admin.begin() as conn:
        try:
            conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        except Exception:
            conn.execute(text(f'DROP DATABASE "{dbname}"'))
    admin.dispose()


def test_postgres_recorder_revalidates_after_lock_wait(pg_factory):
    # A recorder blocked on the user-row lock must re-read the link after
    # acquiring it: if an unlink commits while it waited, the fetched ELO
    # belongs to the old account and must be discarded.
    factory, engine = pg_factory
    user_id = _seed(factory)
    locked, proceed = threading.Event(), threading.Event()
    outcome = {}

    def holder():
        with factory() as db:
            db.execute(text("SET LOCAL lock_timeout = '60s'"))
            db.scalar(select(User.id).where(User.id == user_id).with_for_update())
            locked.set()
            assert proceed.wait(timeout=20)
            # Unlink while still holding the row lock, then release it.
            user = db.get(User, user_id)
            user.faceit_id = None
            db.commit()

    def record():
        with factory() as db:
            outcome["snapshot"] = record_snapshot(db, user_id, "faceit-a", 1000, when=NOW)

    holder_thread = threading.Thread(target=holder)
    recorder_thread = threading.Thread(target=record)
    holder_thread.start()
    assert locked.wait(timeout=10)
    recorder_thread.start()
    # Recorder is now blocked on FOR UPDATE (bounded by its lock_timeout).
    recorder_thread.join(timeout=1.0)
    assert recorder_thread.is_alive()
    proceed.set()
    holder_thread.join(timeout=15)
    recorder_thread.join(timeout=15)
    assert not holder_thread.is_alive() and not recorder_thread.is_alive()
    assert outcome.get("snapshot") is None
    assert _snapshots(factory) == []
    engine.dispose()


def test_postgres_api_and_worker_record_once(pg_factory):
    factory, engine = pg_factory
    user_id = _seed(factory)
    barrier = threading.Barrier(2)

    def notify(snapshot):
        return Notification(
            user_id=user_id,
            event_id=f"sync:{snapshot.id}",
            title="FACEIT statistics synchronized",
        )

    def worker_style():
        barrier.wait(timeout=10)
        with factory() as db:
            record_snapshot(db, user_id, "faceit-a", 1000, when=NOW, before_commit=notify)

    def api_style():
        barrier.wait(timeout=10)
        with factory() as db:
            record_snapshot(db, user_id, "faceit-a", 1000, when=NOW)

    threads = [threading.Thread(target=worker_style), threading.Thread(target=api_style)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()

    with factory() as db:
        snapshots = db.scalars(select(Snapshot)).all()
        notifications = db.scalars(select(Notification)).all()
    assert len(snapshots) == 1
    assert len(notifications) <= 1
    if notifications:
        assert notifications[0].event_id == f"sync:{snapshots[0].id}"
    engine.dispose()


def test_postgres_adjacent_buckets_record_once(pg_factory):
    factory, engine = pg_factory
    user_id = _seed(factory)
    boundary_ts = (int(NOW.timestamp()) // 3300 + 1) * 3300
    t_before = datetime.fromtimestamp(boundary_ts - 1, tz=timezone.utc)
    t_after = datetime.fromtimestamp(boundary_ts + 1, tz=timezone.utc)
    barrier = threading.Barrier(2)

    def record(when, elo):
        barrier.wait(timeout=10)
        with factory() as db:
            record_snapshot(db, user_id, "faceit-a", elo, when=when)

    threads = [
        threading.Thread(target=record, args=(t_before, 1000)),
        threading.Thread(target=record, args=(t_after, 1005)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
        assert not thread.is_alive()
    assert len(_snapshots(factory)) == 1
    engine.dispose()


def test_postgres_stats_requests_do_not_starve_the_pool(pg_factory, monkeypatch):
    """R3-F01: concurrent /v1/stats must not deadlock the connection pool.

    The pool is squeezed to a single connection shared by the request
    (auth) sessions and the recording worker threads. If a request held
    its auth connection while awaiting recording, the recording thread
    could never check out a connection (bounded pool_timeout -> snapshot
    silently lost, response delayed ~10s). The handler releases the
    request connection before awaiting recording, so all requests
    succeed quickly and exactly one snapshot is recorded.
    """
    from app.services.faceit import players, statistics as faceit_statistics

    factory, pg_engine = pg_factory
    _seed(factory)  # faceit-a linked + session token "token"
    small_engine = create_engine(
        pg_engine.url, pool_size=1, max_overflow=0, pool_timeout=10
    )
    small_factory = sessionmaker(small_engine)

    def override():
        with small_factory() as db:
            yield db

    async def player(_player_id):
        return {
            "nickname": "P",
            "games": {"cs2": {"faceit_elo": 1500, "skill_level": 6}},
        }

    async def stats_payload(_player_id):
        return {
            "source": "faceit", "kd": None, "winRate": None, "hs": None,
            "matches": None, "streak": None, "maps": [],
        }

    monkeypatch.setattr(players, "player", player)
    monkeypatch.setattr(faceit_statistics, "statistics", stats_payload)
    monkeypatch.setattr("app.main.SessionLocal", small_factory)
    app.dependency_overrides[db_session] = override
    buckets.clear()
    try:
        def fetch_once(_):
            with TestClient(app) as thread_client:
                thread_client.cookies.set("cs2_session", "token")
                return thread_client.get("/v1/stats").status_code

        import time as _time

        start = _time.monotonic()
        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(fetch_once, range(4)))
        elapsed = _time.monotonic() - start
        assert statuses == [200] * 4
        # Bounded latency: starvation would stall each request on the
        # 10s pool/recording timeouts instead of completing promptly.
        assert elapsed < 15, f"stats requests took {elapsed:.1f}s (pool starvation?)"
        assert _snapshots(factory) == [("faceit-a", 1500)]
    finally:
        app.dependency_overrides.clear()
        small_engine.dispose()
        pg_engine.dispose()
