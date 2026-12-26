"""Real-PostgreSQL concurrency tests for M2 ingestion.

Run only when PG_TEST_DATABASE_URL is set (CI provides it; locally the
``pgserver`` wheel can provide an ephemeral server). Each test uses an
ephemeral database created and dropped by the fixture, mirroring
test_devices_pg.py. Skips explicitly when unavailable.
"""

import os
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.models.database import Base, Device, MatchEvent, Notification, User
from app.services.detector.contracts import DetectorEventV1
from app.services.detector.ingestion import ingest_event

PG_URL = os.environ.get("PG_TEST_DATABASE_URL")
SESSION = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def pg_factory():
    if not PG_URL:
        pytest.skip("PG_TEST_DATABASE_URL not set")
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
    engine = create_engine(make_url(PG_URL).set(database=dbname), pool_size=10)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        db.add(User(steam_id="76561198000000000", nickname="PG"))
        db.commit()
    yield factory, engine
    engine.dispose()
    with admin.begin() as conn:
        try:
            conn.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        except Exception:
            conn.execute(text(f'DROP DATABASE "{dbname}"'))
    admin.dispose()


def _device(factory):
    with factory() as db:
        device = Device(
            id=uuid.uuid4().hex,
            user_id=1,
            name="PG PC",
            platform="linux",
            detector_version="0.2.0",
            status="active",
        )
        db.add(device)
        db.commit()
        return device.id


def _found(device_id, *, seq=1, event_id="match_found_1", confidence=0.9, mono=100.0):
    return DetectorEventV1.model_validate({
        "schema_version": 1,
        "event_id": event_id,
        "device_id": device_id,
        "detector_session_id": SESSION,
        "sequence_number": seq,
        "event_type": "match_found",
        "occurred_at_utc": datetime.now(timezone.utc).isoformat(),
        "monotonic_timestamp": mono,
        "confidence": confidence,
    })


def _expired(device_id, *, seq=2, event_id="match_found_1", mono=110.0):
    return DetectorEventV1.model_validate({
        "schema_version": 1,
        "event_id": event_id,
        "device_id": device_id,
        "detector_session_id": SESSION,
        "sequence_number": seq,
        "event_type": "match_expired",
        "occurred_at_utc": datetime.now(timezone.utc).isoformat(),
        "monotonic_timestamp": mono,
        "confidence": 0.9,
        "expiry_reason": "disappearance",
    })


def _establish_presence(factory, device_id, *, sequence=1):
    """Register + heartbeat (v2) so prompt presence is confirmed (F1
    notification gating) before the raced ingestion."""
    from app.services.detector.contracts import HeartbeatV2
    from app.services.detector.heartbeat import process_heartbeat
    from app.services.detector.ingestion import register_detector_session

    with factory() as db:
        generation = register_detector_session(
            db, device_id, SESSION)["session_generation"]
        return process_heartbeat(db, device_id, HeartbeatV2.model_validate({
            "schema_version": 2,
            "detector_session_id": SESSION,
            "heartbeat_sequence": sequence,
            "session_generation": generation,
            "state": "running",
            "detector_version": "0.2.0",
            "capture_backend": "wayland",
            "fps": 5.0,
            "active_event_id": "match_found_1",
            "frames_processed": 500,
        }))


def _run_concurrently(jobs):
    outcomes = []
    barrier = threading.Barrier(len(jobs))

    def make_worker(fn):
        def worker():
            barrier.wait(timeout=20)
            try:
                outcomes.append(fn())
            except Exception as exc:  # noqa: BLE001
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))
        return worker

    threads = [threading.Thread(target=make_worker(j)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return outcomes


def test_pg_concurrent_duplicate_ingestion_exactly_one_alert(pg_factory):
    factory, _engine = pg_factory
    device_id = _device(factory)
    _establish_presence(factory, device_id)
    model = _found(device_id)
    key = uuid.uuid4().hex

    def job():
        with factory() as db:
            status, _body = ingest_event(db, device_id, model, key)
            return status

    outcomes = _run_concurrently([job] * 6)
    assert outcomes.count(202) == 1, outcomes
    assert outcomes.count(200) == 5, outcomes
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1
        assert len(db.scalars(select(Notification)).all()) == 1


def test_pg_concurrent_conflicting_reuse_one_wins(pg_factory):
    factory, _engine = pg_factory
    device_id = _device(factory)
    winner = _found(device_id, confidence=0.9)
    loser = _found(device_id, confidence=0.5)

    def make(model):
        def job():
            with factory() as db:
                status, _body = ingest_event(db, device_id, model, uuid.uuid4().hex)
                return status
        return job

    outcomes = _run_concurrently([make(winner), make(loser)])
    assert outcomes.count(202) == 1, outcomes
    assert outcomes.count(409) == 1, outcomes
    with factory() as db:
        rows = db.scalars(select(MatchEvent)).all()
        assert len(rows) == 1


def test_pg_concurrent_found_and_expired_consistent_state(pg_factory):
    factory, _engine = pg_factory
    device_id = _device(factory)
    found = _found(device_id, seq=1)
    expired = _expired(device_id, seq=2)

    def make(model):
        def job():
            with factory() as db:
                status, _body = ingest_event(db, device_id, model, uuid.uuid4().hex)
                return status
        return job

    outcomes = _run_concurrently([make(found), make(expired)])
    assert all(isinstance(o, int) for o in outcomes), outcomes
    with factory() as db:
        founds = db.scalars(
            select(MatchEvent).where(MatchEvent.kind == "match_found")
        ).all()
        assert len(founds) == 1
        # Never resurrect: whatever arrived first, the alert is expired.
        assert founds[0].status == "expired"
        # At most one notification (present only if found won the race).
        assert len(db.scalars(select(Notification)).all()) <= 1


def test_pg_concurrent_same_sequence_one_wins(pg_factory):
    """Two different events claiming the same sequence number in one
    session: exactly one is accepted, the other gets 409."""
    factory, _engine = pg_factory
    device_id = _device(factory)
    first = _found(device_id, seq=1, event_id="match_found_a")
    second = _found(device_id, seq=1, event_id="match_found_b")

    def make(model):
        def job():
            with factory() as db:
                status, _body = ingest_event(db, device_id, model, uuid.uuid4().hex)
                return status
        return job

    outcomes = _run_concurrently([make(first), make(second)])
    assert outcomes.count(202) == 1, outcomes
    assert outcomes.count(409) == 1, outcomes
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1


def test_pg_cleanup_racing_ingestion(pg_factory):
    """Retention purge running concurrently with duplicate ingestion
    must not error or break the one-alert invariant."""
    from app.services.detector.retention import purge_expired_detector_data

    factory, _engine = pg_factory
    device_id = _device(factory)
    model = _found(device_id)
    key = uuid.uuid4().hex

    def ingest_job():
        with factory() as db:
            status, _body = ingest_event(db, device_id, model, key)
            return status

    def purge_job():
        with factory() as db:
            for _ in range(10):
                purge_expired_detector_data(
                    db, now=datetime.now(timezone.utc)
                )
                db.commit()
        return 200

    outcomes = _run_concurrently([ingest_job, ingest_job, purge_job, purge_job])
    assert outcomes.count(202) == 1, outcomes
    assert all(o in (200, 202) for o in outcomes), outcomes
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1


def test_pg_concurrent_heartbeats_and_ingestion(pg_factory):
    from app.services.detector.contracts import HeartbeatV2
    from app.services.detector.heartbeat import process_heartbeat
    from app.services.detector.ingestion import register_detector_session

    factory, _engine = pg_factory
    device_id = _device(factory)
    found = _found(device_id, seq=1)
    with factory() as db:
        generation = register_detector_session(
            db, device_id, SESSION)["session_generation"]
    beat = HeartbeatV2.model_validate({
        "schema_version": 2,
        "detector_session_id": SESSION,
        "heartbeat_sequence": 1,
        "session_generation": generation,
        "state": "running",
        "detector_version": "0.2.0",
        "capture_backend": "wayland",
        "fps": 5.0,
        "active_event_id": "match_found_1",
        "frames_processed": 500,
    })

    def beat_job():
        with factory() as db:
            process_heartbeat(db, device_id, beat)
            return 200

    def found_job():
        with factory() as db:
            status, _body = ingest_event(db, device_id, found, uuid.uuid4().hex)
            return status

    outcomes = _run_concurrently([beat_job, found_job, beat_job])
    assert all(o in (200, 202) for o in outcomes), outcomes
    with factory() as db:
        device = db.get(Device, device_id)
        assert device.last_heartbeat_at is not None
        assert len(db.scalars(select(MatchEvent)).all()) == 1
