"""PostgreSQL integration tests for M1 atomicity.

Run only when PG_TEST_DATABASE_URL is set (CI provides it); each test
uses an ephemeral database created and dropped by the fixture, mirroring
test_elo_recording.py. Skips explicitly when unavailable — never passes
silently.
"""

import os
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.models.database import Base, User
from app.services.detector import pairing as pairing_service
from app.services.detector import tokens as token_service

PG_URL = os.environ.get("PG_TEST_DATABASE_URL")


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
    engine = create_engine(make_url(PG_URL).set(database=dbname))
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


def test_postgres_concurrent_claim_exactly_one_wins(pg_factory):
    factory, _engine = pg_factory
    with factory() as db:
        challenge, secret, _code = pairing_service.create_challenge(db, 1)
        challenge_id = challenge.id
    outcomes = []
    barrier = threading.Barrier(4)

    def worker():
        with factory() as db:
            barrier.wait(timeout=15)
            try:
                pairing_service.claim_device(
                    db,
                    challenge_id=challenge_id,
                    secret=secret,
                    code=None,
                    device_name="PC",
                    platform="windows",
                    detector_version="0.2.0",
                    capture_backend="mss",
                )
                outcomes.append("ok")
            except Exception as exc:  # noqa: BLE001
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count(410) == 3, outcomes


def test_postgres_concurrent_refresh_exactly_one_wins(pg_factory):
    factory, _engine = pg_factory
    # Seed an active device + refresh family directly (HTTP flow is
    # covered by test_devices.py on SQLite).
    from app.models.database import Device

    with factory() as db:
        device = Device(
            id=uuid.uuid4().hex,
            user_id=1,
            name="PC",
            platform="windows",
            detector_version="0.2.0",
            status="active",
        )
        db.add(device)
        db.commit()
        refresh, _family_id = token_service.issue_refresh_family(db, device)
        device_id = device.id
    outcomes = []
    barrier = threading.Barrier(2)

    def worker():
        with factory() as db:
            barrier.wait(timeout=15)
            try:
                token_service.rotate_refresh(db, refresh)
                outcomes.append("ok")
            except Exception as exc:  # noqa: BLE001
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count(401) == 1, outcomes
    # Reuse detection revoked the family: even the winner's new refresh
    # token must be rejected afterwards. (Winner's token is not exposed
    # here, so assert the original token stays dead.)
    with factory() as db:
        with pytest.raises(Exception) as exc_info:
            token_service.rotate_refresh(db, refresh)
        assert getattr(exc_info.value, "status_code", None) == 401
    assert device_id
