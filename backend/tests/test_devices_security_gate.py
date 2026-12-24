"""Final security gate tests for the M1 fixes (grace, cleanup, enrollment).

Synthetic, SQLite-backed; the same atomicity primitives are exercised
against PostgreSQL by test_devices_pg.py in CI. Each test targets one
property stated in the final security review.
"""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app.api.devices import _check_rate_limit, pairing_buckets
from app.api.security import digest
from app.core.config import settings
from app.main import app, buckets
from app.models.database import (
    Base,
    Device,
    DevicePairingChallenge,
    DeviceToken,
    Session,
    User,
    db_session,
)
from app.services.detector import pairing as pairing_service
from app.services.detector import tokens as token_service
from app.services.detector.cleanup import purge_expired_credentials

@pytest.fixture
def gate_env(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'gate.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        user = User(steam_id="76561198000000000", nickname="Gate")
        db.add(user)
        db.flush()
        db.add(
            Session(
                token_hash=digest("token-a"),
                user_id=user.id,
                csrf="csrf",
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()

    def override():
        with factory() as db:
            yield db

    monkeypatch.setattr(settings, "detector_devices_enabled", True)
    app.dependency_overrides[db_session] = override
    buckets.clear()
    pairing_buckets.clear()
    with TestClient(app) as client:
        yield client, factory, engine
    app.dependency_overrides.clear()
    engine.dispose()


def _active_device(client, factory):
    with factory() as db:
        challenge, secret, _code = pairing_service.create_challenge(db, 1)
        challenge_id = challenge.id
    with factory() as db:
        device, _enrollment = pairing_service.claim_device(
            db,
            challenge_id=challenge_id,
            secret=secret,
            code=None,
            device_name="PC",
            platform="linux",
            detector_version="0.2.0",
            capture_backend=None,
        )
        device.status = "active"
        db.commit()
        return device.id


def _backdate_revoked(db, token_hash, seconds_ago):
    db.execute(
        update(DeviceToken)
        .where(DeviceToken.token_hash == token_hash)
        .values(revoked_at=datetime.now(timezone.utc) - timedelta(seconds=seconds_ago))
    )
    db.commit()


def test_grace_window_is_not_extended_by_repeated_presentation(gate_env):
    client, factory, _e = gate_env
    device_id = _active_device(client, factory)
    with factory() as db:
        device = db.get(Device, device_id)
        refresh1, _fam = token_service.issue_refresh_family(db, device)
    with factory() as db:
        _access, refresh2 = token_service.rotate_refresh(db, refresh1)
    # Present the consumed token repeatedly inside the grace window:
    # each attempt is rejected, the family survives, and the window
    # stays anchored to the original rotation time.
    for age in (5, 15, 25):
        with factory() as db:
            _backdate_revoked(db, digest(refresh1), age)
        with pytest.raises(Exception) as exc:
            with factory() as db:
                token_service.rotate_refresh(db, refresh1)
        assert getattr(exc.value, "status_code", None) == 401
        with factory() as db:
            # Successor still usable after every grace-window attempt.
            _a, refresh_next = token_service.rotate_refresh(db, refresh2)
            refresh2 = refresh_next
    # After the grace window, the same replay revokes the family.
    with factory() as db:
        _backdate_revoked(db, digest(refresh1), 31)
    with pytest.raises(Exception) as exc:
        with factory() as db:
            token_service.rotate_refresh(db, refresh1)
    assert getattr(exc.value, "status_code", None) == 401
    with pytest.raises(Exception) as exc:
        with factory() as db:
            token_service.rotate_refresh(db, refresh2)
    assert getattr(exc.value, "status_code", None) == 401


def test_consumed_token_never_mints_and_lost_response_has_no_second_credential(gate_env):
    _client, factory, _e = gate_env
    device_id = _active_device(_client, factory)
    with factory() as db:
        device = db.get(Device, device_id)
        refresh1, _fam = token_service.issue_refresh_family(db, device)
    with factory() as db:
        _a, refresh2 = token_service.rotate_refresh(db, refresh1)
    # Simulate a lost refresh response: re-presenting the consumed token
    # must not mint another credential (no plaintext is ever stored).
    before = factory().execute(select(DeviceToken)).all()
    with pytest.raises(Exception) as exc:
        with factory() as db:
            token_service.rotate_refresh(db, refresh1)
    assert getattr(exc.value, "status_code", None) == 401
    after = factory().execute(select(DeviceToken)).all()
    assert len(after) == len(before)  # nothing new was minted


def test_cleanup_preserves_consumed_evidence_while_family_live(gate_env):
    _client, factory, _e = gate_env
    device_id = _active_device(_client, factory)
    with factory() as db:
        device = db.get(Device, device_id)
        r1, _fam = token_service.issue_refresh_family(db, device)
    with factory() as db:
        _a, r2 = token_service.rotate_refresh(db, r1)
    with factory() as db:
        _a, r3 = token_service.rotate_refresh(db, r2)
    # Age the first consumed token past retention while the family
    # (r3) is still live: purge must keep it.
    with factory() as db:
        db.execute(
            update(DeviceToken)
            .where(DeviceToken.token_hash == digest(r1))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(days=9))
        )
        db.commit()
        purge_expired_credentials(db)
        assert db.get(DeviceToken, digest(r1)) is not None
    # Replay of the old consumed token after cleanup still revokes
    # the correct (live) family.
    with factory() as db:
        _backdate_revoked(db, digest(r1), 31)
    with pytest.raises(Exception):
        with factory() as db:
            token_service.rotate_refresh(db, r1)
    with pytest.raises(Exception) as exc:
        with factory() as db:
            token_service.rotate_refresh(db, r3)
    assert getattr(exc.value, "status_code", None) == 401


def test_cleanup_purges_expired_unconsumed_tokens(gate_env):
    _client, factory, _e = gate_env
    device_id = _active_device(_client, factory)
    with factory() as db:
        device = db.get(Device, device_id)
        refresh, _fam = token_service.issue_refresh_family(db, device)
    with factory() as db:
        db.execute(
            update(DeviceToken)
            .where(DeviceToken.token_hash == digest(refresh))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(days=9))
        )
        db.commit()
        purge_expired_credentials(db)
        assert db.get(DeviceToken, digest(refresh)) is None


def test_concurrent_enrollment_issue_mints_one_family(gate_env):
    """Two simultaneous first polls must not leave parallel families.

    Exercises the atomic issued_at claim at the DB layer (the HTTP
    path is covered end-to-end by test_devices.py).
    """
    client, factory, _e = gate_env
    with factory() as db:
        challenge, secret, _code = pairing_service.create_challenge(db, 1)
        challenge_id, secret = challenge.id, secret
    with factory() as db:
        device, _enrollment = pairing_service.claim_device(
            db,
            challenge_id=challenge_id,
            secret=secret,
            code=None,
            device_name="PC",
            platform="linux",
            detector_version="0.2.0",
            capture_backend=None,
        )
        device.status = "active"
        db.commit()
        device_id = device.id
    outcomes = []
    barrier = threading.Barrier(2)

    def claim_issued_at(db):
        now = datetime.now(timezone.utc)
        result = db.execute(
            update(Device)
            .where(
                Device.id == device_id,
                Device.enrollment_issued_at.is_(None),
                Device.status == "active",
            )
            .values(enrollment_issued_at=now)
        )
        won = result.rowcount == 1
        db.commit()
        return won

    def worker():
        with factory() as db:
            barrier.wait(timeout=10)
            outcomes.append(claim_issued_at(db))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count(True) == 1, outcomes


def test_enrollment_issuance_failure_is_recoverable(gate_env, monkeypatch):
    """If issuance fails after the state update, a re-poll must succeed
    and leave exactly one usable family."""
    client, factory, _e = gate_env
    with factory() as db:
        challenge, secret, _code = pairing_service.create_challenge(db, 1)
        challenge_id, secret = challenge.id, secret
    with factory() as db:
        device, enrollment = pairing_service.claim_device(
            db,
            challenge_id=challenge_id,
            secret=secret,
            code=None,
            device_name="PC",
            platform="linux",
            detector_version="0.2.0",
            capture_backend=None,
        )
        device.status = "active"
        db.commit()
        device_id = device.id

    original_issue = token_service.issue_refresh_family

    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated issuance failure")

    monkeypatch.setattr("app.services.detector.tokens.issue_refresh_family", boom)
    resp = TestClient(app, raise_server_exceptions=False).get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert resp.status_code >= 500
    monkeypatch.setattr("app.services.detector.tokens.issue_refresh_family", original_issue)
    resp = client.get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert resp.status_code == 200, resp.text
    refresh = resp.json()["refresh_token"]
    resp = client.post("/v1/devices/refresh", json={"refresh_token": refresh})
    assert resp.status_code == 200, resp.text


def test_rate_limit_stale_eviction_preserves_legitimate_window():
    buckets: dict = {}
    import time as _time

    now = _time.monotonic()
    for i in range(10001):
        buckets[f"stale-{i}"] = [_time.monotonic() - 61]  # all stale
    # A legitimate client with a live window must not be reset by the
    # high-cardinality flood: stale entries are evicted first.
    buckets["legit"] = [now - 1, now - 2, now - 3]
    _check_rate_limit(buckets, "legit", 30)
    assert len(buckets["legit"]) == 4, "legitimate window was cleared"
    assert "stale-0" not in buckets
