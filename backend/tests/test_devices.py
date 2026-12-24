"""Phase 02-B M1 tests: pairing, device auth, ownership, revocation.

All synthetic, SQLite-backed; PostgreSQL concurrency is covered by
test_devices_pg.py. Feature flag is enabled per-test via monkeypatch.
"""

import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app.api.devices import enrollment_buckets, pairing_buckets, refresh_buckets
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


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'devices.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        for steam_id, token in (
            ("76561198000000000", "token-a"),
            ("76561198000000001", "token-b"),
        ):
            user = User(steam_id=steam_id, nickname="Test")
            db.add(user)
            db.flush()
            db.add(
                Session(
                    token_hash=digest(token),
                    user_id=user.id,
                    csrf="csrf",
                    expires=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            )
        db.commit()
    monkeypatch.setattr(settings, "detector_devices_enabled", True)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()
    pairing_buckets.clear()
    refresh_buckets.clear()
    enrollment_buckets.clear()
    with TestClient(app) as client:
        yield client, factory, engine
    app.dependency_overrides.clear()
    engine.dispose()


def as_user(client, token: str, csrf: str = "csrf"):
    client.cookies.set("cs2_session", token)
    return {"X-CSRF-Token": csrf}


def create_challenge(client, token="token-a"):
    resp = client.post(
        "/v1/devices/pairing-challenges", json={}, headers=as_user(client, token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def claim(client, challenge: dict, *, use_typed: bool = False):
    parsed = parse_qs(urlparse(challenge["qr_payload"]).query)
    body = {
        "challenge_id": challenge["challenge_id"],
        "device_name": "Gaming PC",
        "platform": "linux",
        "detector_version": "0.2.0",
        "capture_backend": "wayland",
    }
    if use_typed:
        body["code"] = challenge["typed_code"]
    else:
        body["secret"] = parsed["secret"][0]
    return client.post("/v1/devices/pair", json=body)


def pair_and_confirm(client, factory, *, use_typed: bool = False, owner: str = "token-a"):
    challenge = create_challenge(client, owner)
    claimed = claim(client, challenge, use_typed=use_typed)
    assert claimed.status_code == 201, claimed.text
    device_id = claimed.json()["device_id"]
    enrollment = claimed.json()["enrollment_token"]
    confirmed = client.post(
        f"/v1/devices/{device_id}/confirm",
        headers=as_user(client, owner),
    )
    assert confirmed.status_code == 200, confirmed.text
    status = client.get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert status.status_code == 200, status.text
    return device_id, status.json()["refresh_token"]


def access_token(client, refresh: str) -> str:
    resp = client.post("/v1/devices/refresh", json={"refresh_token": refresh})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_disabled_feature_flag_returns_404(env, monkeypatch):
    client, _factory, _engine = env
    monkeypatch.setattr(settings, "detector_devices_enabled", False)
    assert (
        client.post(
            "/v1/devices/pairing-challenges", json={}, headers=as_user(client, "token-a")
        ).status_code
        == 404
    )
    assert client.get("/v1/devices").status_code == 404
    assert client.post("/v1/devices/refresh", json={"refresh_token": "x"}).status_code == 404


def test_pairing_requires_csrf(env):
    client, _f, _e = env
    client.cookies.set("cs2_session", "token-a")
    assert client.post("/v1/devices/pairing-challenges", json={}).status_code == 403


def test_successful_pairing_via_qr_secret(env):
    client, _f, _e = env
    challenge = create_challenge(client)
    assert len(challenge["qr_payload"]) > 30
    claimed = claim(client, challenge)
    assert claimed.status_code == 201
    assert claimed.json()["enrollment_token"]


def test_successful_pairing_via_typed_code(env):
    client, _f, _e = env
    device_id, _refresh = pair_and_confirm(client, _f, use_typed=True)
    listed = client.get("/v1/devices", headers=as_user(client, "token-a"))
    assert listed.status_code == 200
    assert [d["device_id"] for d in listed.json()] == [device_id]
    assert listed.json()[0]["status"] == "active"


def test_pending_device_cannot_enroll_before_confirmation(env):
    client, _f, _e = env
    challenge = create_challenge(client)
    claimed = claim(client, challenge)
    resp = client.get(
        f"/v1/devices/{claimed.json()['device_id']}/enrollment-status",
        headers={"Authorization": f"Bearer {claimed.json()['enrollment_token']}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "pending"
    assert "refresh_token" not in resp.json()


def test_invalid_unknown_and_wrong_code(env):
    client, _f, _e = env
    challenge = create_challenge(client)
    assert claim(client, {**challenge, "challenge_id": "nope"}).status_code == 404
    body = {
        "challenge_id": challenge["challenge_id"],
        "secret": "wrong-secret-value",
        "device_name": "PC",
        "platform": "linux",
        "detector_version": "0.2.0",
    }
    assert client.post("/v1/devices/pair", json=body).status_code == 401


def test_expired_challenge(env):
    client, factory, _e = env
    challenge = create_challenge(client)
    with factory() as db:
        db.execute(
            update(DevicePairingChallenge)
            .where(DevicePairingChallenge.id == challenge["challenge_id"])
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
        db.commit()
    assert claim(client, challenge).status_code == 410


def test_reused_challenge_is_rejected(env):
    client, _f, _e = env
    challenge = create_challenge(client)
    assert claim(client, challenge).status_code == 201
    assert claim(client, challenge).status_code == 410


def test_concurrent_claim_exactly_one_wins(env):
    _client, factory, _e = env
    with factory() as db:
        challenge, secret, _code = pairing_service.create_challenge(db, 1)
        challenge_id = challenge.id
    outcomes = []
    barrier = threading.Barrier(2)

    def worker():
        with factory() as db:
            barrier.wait(timeout=10)
            try:
                pairing_service.claim_device(
                    db,
                    challenge_id=challenge_id,
                    secret=secret,
                    code=None,
                    device_name="PC",
                    platform="linux",
                    detector_version="0.2.0",
                    capture_backend="wayland",
                )
                outcomes.append("ok")
            except Exception as exc:  # noqa: BLE001 - record outcome only
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count("ok") == 1, outcomes
    assert outcomes.count(410) == 1, outcomes


def test_challenge_hourly_rate_limit(env):
    client, _f, _e = env
    for _ in range(5):
        assert client.post(
            "/v1/devices/pairing-challenges", json={}, headers=as_user(client, "token-a")
        ).status_code == 201
    assert (
        client.post(
            "/v1/devices/pairing-challenges", json={}, headers=as_user(client, "token-a")
        ).status_code
        == 429
    )


def test_confirm_and_list_are_owner_scoped(env):
    client, _f, _e = env
    device_id, _refresh = pair_and_confirm(client, _f)
    # Other account sees nothing and cannot act on the device.
    assert client.get("/v1/devices", headers=as_user(client, "token-b")).json() == []
    assert (
        client.post(
            f"/v1/devices/{device_id}/confirm", headers=as_user(client, "token-b")
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/v1/devices/{device_id}", headers=as_user(client, "token-b"))
        .status_code
        == 404
    )


def test_access_token_and_expiry(env):
    client, factory, _e = env
    device_id, refresh = pair_and_confirm(client, factory)
    token = access_token(client, refresh)
    resp = client.get("/v1/devices/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200 and resp.json()["device_id"] == device_id
    with factory() as db:
        db.execute(
            update(DeviceToken)
            .where(DeviceToken.token_hash == digest(token))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
        db.commit()
    assert (
        client.get("/v1/devices/me", headers={"Authorization": f"Bearer {token}"})
        .status_code
        == 401
    )


def test_refresh_rotation_and_reuse_revokes_family(env):
    client, factory, _e = env
    _device_id, refresh1 = pair_and_confirm(client, factory)
    rotated = client.post("/v1/devices/refresh", json={"refresh_token": refresh1})
    assert rotated.status_code == 200
    refresh2 = rotated.json()["refresh_token"]
    assert refresh2 != refresh1
    # Immediate re-presentation is a concurrent duplicate (grace window):
    # rejected, but the winner's successor token stays usable.
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh1}).status_code
        == 401
    )
    rotated2 = client.post("/v1/devices/refresh", json={"refresh_token": refresh2})
    assert rotated2.status_code == 200, rotated2.text
    refresh3 = rotated2.json()["refresh_token"]
    # Presenting a long-rotated token after the grace window is reuse:
    # the whole family is revoked, including refresh3.
    with factory() as db:
        db.execute(
            update(DeviceToken)
            .where(DeviceToken.token_hash == digest(refresh1))
            .values(revoked_at=datetime.now(timezone.utc) - timedelta(seconds=31))
        )
        db.commit()
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh1}).status_code
        == 401
    )
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh3}).status_code
        == 401
    )


def test_concurrent_refresh_exactly_one_wins(env):
    client, factory, _e = env
    _device_id, refresh = pair_and_confirm(client, factory)
    outcomes = []
    barrier = threading.Barrier(2)

    def worker():
        with factory() as db:
            barrier.wait(timeout=10)
            try:
                outcomes.append(("ok",) + token_service.rotate_refresh(db, refresh))
            except Exception as exc:  # noqa: BLE001
                outcomes.append((getattr(exc, "status_code", type(exc).__name__),))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len([o for o in outcomes if o[0] == "ok"]) == 1, outcomes
    assert len([o for o in outcomes if o[0] == 401]) == 1, outcomes
    # The winner's new refresh token survives the loser's duplicate attempt.
    winner_refresh = next(o[2] for o in outcomes if o[0] == "ok")
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": winner_refresh}).status_code
        == 200
    )


def test_revocation_invalidates_access_and_refresh(env):
    client, _f, _e = env
    device_id, refresh = pair_and_confirm(client, _f)
    token = access_token(client, refresh)
    assert client.get("/v1/devices/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert (
        client.delete(f"/v1/devices/{device_id}", headers=as_user(client, "token-a"))
        .status_code
        == 200
    )
    assert (
        client.get("/v1/devices/me", headers={"Authorization": f"Bearer {token}"})
        .status_code
        == 401
    )
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh}).status_code
        == 401
    )
    listed = client.get("/v1/devices", headers=as_user(client, "token-a")).json()
    assert listed[0]["status"] == "revoked"


def test_tokens_stored_hash_only(env):
    client, factory, _e = env
    _device_id, refresh = pair_and_confirm(client, factory)
    token = access_token(client, refresh)
    with factory() as db:
        rows = db.scalars(select(DeviceToken)).all()
        assert rows
        for row in rows:
            assert row.token_hash not in {refresh, token}
        hashes = {r.token_hash for r in rows}
        assert digest(refresh) in hashes or digest(token) in hashes
        challenges = db.scalars(select(DevicePairingChallenge)).all()
        assert all(c.secret_hash != c.code_hash for c in challenges)


def test_steam_session_regression_with_devices_enabled(env):
    client, _f, _e = env
    resp = client.get("/v1/me", headers=as_user(client, "token-a"))
    assert resp.status_code == 200
    assert resp.json()["steamId"] == "76561198000000000"
    device_id, _refresh = pair_and_confirm(client, _f)
    assert client.get("/v1/me", headers=as_user(client, "token-a")).status_code == 200
    assert device_id


def test_enrollment_response_loss_recovers_without_repair(env):
    """A lost enrollment response must not strand the device: re-polling
    with the same enrollment token issues a replacement refresh token
    while the first family is unused, and closes once used."""
    client, _f, _e = env
    challenge = create_challenge(client)
    claimed = claim(client, challenge)
    device_id = claimed.json()["device_id"]
    enrollment = claimed.json()["enrollment_token"]
    client.post(f"/v1/devices/{device_id}/confirm", headers=as_user(client, "token-a"))
    first = client.get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert first.status_code == 200
    refresh1 = first.json()["refresh_token"]
    # Simulate a lost response: re-poll before any refresh is made.
    second = client.get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert second.status_code == 200, second.text
    refresh2 = second.json()["refresh_token"]
    assert refresh2 != refresh1
    # The superseded first family is dead; the replacement works.
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh1}).status_code
        == 401
    )
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": refresh2}).status_code
        == 200
    )
    # Once a refresh has been used (access token minted), enrollment closes.
    assert (
        client.get(
            f"/v1/devices/{device_id}/enrollment-status",
            headers={"Authorization": f"Bearer {enrollment}"},
        ).status_code
        == 410
    )


def test_refresh_rate_limit(env):
    client, _f, _e = env
    for _ in range(30):
        assert (
            client.post("/v1/devices/refresh", json={"refresh_token": "x" * 32}).status_code
            == 401
        )
    assert (
        client.post("/v1/devices/refresh", json={"refresh_token": "x" * 32}).status_code
        == 429
    )


def test_credential_responses_are_not_cacheable(env):
    client, _f, _e = env
    _device_id, refresh = pair_and_confirm(client, _f)
    resp = client.post("/v1/devices/refresh", json={"refresh_token": refresh})
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
    challenge = create_challenge(client)
    assert claim(client, challenge).headers["Cache-Control"] == "no-store"


def test_purge_expired_credentials(env):
    from app.services.detector.cleanup import purge_expired_credentials

    client, factory, _e = env
    challenge = create_challenge(client)
    claimed = claim(client, challenge)
    device_id = claimed.json()["device_id"]
    with factory() as db:
        db.execute(
            update(DevicePairingChallenge)
            .where(DevicePairingChallenge.id == challenge["challenge_id"])
            .values(expires_at=datetime.now(timezone.utc) - timedelta(days=2))
        )
        # Pending device with an expired enrollment token.
        db.execute(
            update(Device)
            .where(Device.id == device_id)
            .values(enrollment_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
        db.commit()
    with factory() as db:
        purge_expired_credentials(db)
        assert db.get(DevicePairingChallenge, challenge["challenge_id"]) is None
        device = db.get(Device, device_id)
        assert device.enrollment_token_hash is None
        assert device.enrollment_expires_at is None
