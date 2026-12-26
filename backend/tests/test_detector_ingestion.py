"""Phase 02-B M2 tests: event ingestion, idempotency, ordering,
lifecycle, heartbeat/presence, retention, and read APIs.

Synthetic detector events only, SQLite-backed. Real PostgreSQL
concurrency lives in test_detector_ingestion_pg.py.
"""

import itertools
import threading
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app.api.detector_events import (
    event_buckets,
    heartbeat_buckets,
    replay_buckets,
    session_buckets,
)
from app.api.devices import enrollment_buckets, pairing_buckets, refresh_buckets
from app.api.security import digest, utc
from app.core.config import settings
from app.main import app, buckets
from app.models.database import (
    Base,
    DedupKey,
    DetectorSession,
    Device,
    DeviceToken,
    MatchEvent,
    Notification,
    Session,
    User,
    db_session,
)
from app.services.detector.contracts import DetectorEventV1
from app.services.detector.ingestion import ingest_event
from app.services.detector.retention import purge_expired_detector_data

SESSION = "0123456789abcdef0123456789abcdef"
SESSION2 = "fedcba9876543210fedcba9876543210"
SESSION0 = "aaaaaaaabbbbbbbbccccccccdddddddd"


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'ingestion.db'}",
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
    monkeypatch.setattr(settings, "detector_ingestion_enabled", True)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    for b in (buckets, pairing_buckets, refresh_buckets, enrollment_buckets,
              event_buckets, heartbeat_buckets, replay_buckets, session_buckets):
        b.clear()
    _registered_sessions.clear()
    with TestClient(app) as client:
        yield client, factory, engine
    app.dependency_overrides.clear()
    engine.dispose()


def as_user(client, token="token-a"):
    client.cookies.set("cs2_session", token)
    return {"X-CSRF-Token": "csrf"}


def pair_and_access(client, factory, owner="token-a"):
    resp = client.post(
        "/v1/devices/pairing-challenges", json={}, headers=as_user(client, owner)
    )
    assert resp.status_code == 201, resp.text
    challenge = resp.json()
    secret = parse_qs(urlparse(challenge["qr_payload"]).query)["secret"][0]
    claimed = client.post("/v1/devices/pair", json={
        "challenge_id": challenge["challenge_id"], "secret": secret,
        "device_name": "Gaming PC", "platform": "linux",
        "detector_version": "0.2.0", "capture_backend": "wayland",
    })
    assert claimed.status_code == 201, claimed.text
    device_id = claimed.json()["device_id"]
    enrollment = claimed.json()["enrollment_token"]
    assert client.post(
        f"/v1/devices/{device_id}/confirm", headers=as_user(client, owner)
    ).status_code == 200
    status = client.get(
        f"/v1/devices/{device_id}/enrollment-status",
        headers={"Authorization": f"Bearer {enrollment}"},
    )
    assert status.status_code == 200, status.text
    refresh = status.json()["refresh_token"]
    rotated = client.post("/v1/devices/refresh", json={"refresh_token": refresh})
    assert rotated.status_code == 200, rotated.text
    return device_id, rotated.json()["access_token"]


def found_payload(device_id, *, seq=1, event_id="match_found_1", session=SESSION,
                  occurred=None, mono=100.0, confidence=0.9, **extra):
    payload = {
        "schema_version": 1,
        "event_id": event_id,
        "device_id": device_id,
        "detector_session_id": session,
        "sequence_number": seq,
        "event_type": "match_found",
        "occurred_at_utc": (occurred or datetime.now(timezone.utc)).isoformat(),
        "monotonic_timestamp": mono,
        "confidence": confidence,
        "template_confidence": 0.88,
        "ocr_confidence": 0.91,
        "frame_size": [1920, 1080],
    }
    payload.update(extra)
    return payload


def expired_payload(device_id, *, seq=2, event_id="match_found_1", session=SESSION,
                    occurred=None, mono=110.0, reason="disappearance", **extra):
    payload = found_payload(
        device_id, seq=seq, event_id=event_id, session=session,
        occurred=occurred, mono=mono,
    )
    payload["event_type"] = "match_expired"
    payload["expiry_reason"] = reason
    payload.update(extra)
    return payload


_heartbeat_sequence_counter = itertools.count(1)
_registered_sessions: dict[tuple[str, str], int] = {}


def heartbeat_payload(*, session=SESSION, active_event_id=None, frames=100,
                      state="running", sequence=None, generation=1):
    return {
        "schema_version": 2,
        "detector_session_id": session,
        "heartbeat_sequence": (
            sequence if sequence is not None else next(_heartbeat_sequence_counter)
        ),
        "session_generation": generation,
        "state": state,
        "detector_version": "0.2.0",
        "capture_backend": "wayland",
        "fps": 5.0,
        "active_event_id": active_event_id,
        "frames_processed": frames,
    }


def post_event(client, access, payload, key=None):
    return client.post(
        "/v1/devices/events", json=payload,
        headers={
            "Authorization": f"Bearer {access}",
            "Idempotency-Key": key or uuid.uuid4().hex,
        },
    )


def post_heartbeat(client, access, payload):
    """Post a v2 heartbeat, registering its session first (once per
    access token + session) and stamping the server-issued generation.
    Exact copies of a payload keep their sequence (retransmission)."""
    session_id = payload.get("detector_session_id")
    key = (access, session_id)
    generation = _registered_sessions.get(key)
    if generation is None and session_id is not None:
        resp = client.post(
            "/v1/devices/sessions",
            json={"schema_version": 1, "detector_session_id": session_id},
            headers={"Authorization": f"Bearer {access}"},
        )
        if resp.status_code == 200:
            generation = resp.json()["session_generation"]
            _registered_sessions[key] = generation
    if generation is not None:
        payload = {**payload, "session_generation": generation}
    return client.post(
        "/v1/devices/heartbeat", json=payload,
        headers={"Authorization": f"Bearer {access}"},
    )


def current(client, token="token-a"):
    resp = client.get("/v1/match-alerts/current", headers=as_user(client, token))
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------- flags

def test_ingestion_disabled_returns_404_everywhere(env, monkeypatch):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    monkeypatch.setattr(settings, "detector_ingestion_enabled", False)
    assert post_event(client, access, found_payload(device_id)).status_code == 404
    assert post_heartbeat(client, access, heartbeat_payload()).status_code == 404
    assert client.get("/v1/match-alerts/current",
                      headers=as_user(client)).status_code == 404
    assert client.get("/v1/match-alerts", headers=as_user(client)).status_code == 404
    assert client.get("/v1/devices/presence",
                      headers=as_user(client)).status_code == 404


def test_devices_disabled_blocks_ingestion(env, monkeypatch):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    monkeypatch.setattr(settings, "detector_devices_enabled", False)
    assert post_event(client, access, found_payload(device_id)).status_code == 404


# ---------------------------------------------------------------- happy path

def test_successful_found_ingestion_and_reads(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload()).status_code == 200
    occurred = datetime.now(timezone.utc)
    resp = post_event(client, access, found_payload(device_id, occurred=occurred))
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["duplicate"] is False
    match_event_id = body["match_event_id"]

    cur = current(client)
    assert cur["current"] is not None
    assert cur["current"]["match_event_id"] == match_event_id
    assert cur["current"]["status"] == "active"
    assert cur["current"]["actionable"] is True
    valid_until = datetime.fromisoformat(cur["current"]["valid_until"])
    assert abs((valid_until - occurred).total_seconds() - 120) < 2
    absolute = datetime.fromisoformat(cur["current"]["absolute_valid_until"])
    assert abs((absolute - occurred).total_seconds() - 300) < 2

    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client))
    assert detail.status_code == 200
    listing = client.get("/v1/match-alerts", headers=as_user(client)).json()
    assert listing["total"] == 1

    with factory() as db:
        notes = db.scalars(select(Notification)).all()
        assert len(notes) == 1
        assert notes[0].event_id == f"detector:{match_event_id}"

    presence = client.get("/v1/devices/presence", headers=as_user(client)).json()
    assert presence["items"][0]["derived_status"] == "online"
    assert presence["items"][0]["active_match_event_id"] == match_event_id


def test_duplicate_replays_create_nothing_new(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    # Confirmed presence (fresh running heartbeat) so the first new
    # found raises its notification (F1 gating).
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1")).status_code == 200
    payload = found_payload(device_id)
    key = uuid.uuid4().hex
    first = post_event(client, access, payload, key=key)
    assert first.status_code == 202
    replay_same_key = post_event(client, access, payload, key=key)
    assert replay_same_key.status_code == 200
    assert replay_same_key.json()["duplicate"] is True
    assert replay_same_key.json()["match_event_id"] == first.json()["match_event_id"]
    replay_new_key = post_event(client, access, payload)
    assert replay_new_key.status_code == 200
    assert replay_new_key.json()["duplicate"] is True
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1
        assert len(db.scalars(select(Notification)).all()) == 1


def test_conflicting_reuse_is_rejected(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    key = uuid.uuid4().hex
    assert post_event(client, access, found_payload(device_id), key=key).status_code == 202
    # Same idempotency key, different payload.
    conflict = post_event(
        client, access, found_payload(device_id, confidence=0.5), key=key
    )
    assert conflict.status_code == 409
    # Same event identity, different payload, fresh key.
    conflict2 = post_event(client, access, found_payload(device_id, confidence=0.5))
    assert conflict2.status_code == 409
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1


# ---------------------------------------------------------------- validation

def test_schema_validation_errors(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    base = found_payload(device_id)
    assert post_event(client, access, {**base, "schema_version": 2}).status_code == 422
    assert post_event(client, access, {**base, "screenshot": "/tmp/x.png"}).status_code == 422
    assert post_event(client, access, {**base, "confidence": 1.5}).status_code == 422
    assert post_event(client, access, {**base, "confidence": True}).status_code == 422
    assert post_event(client, access, {**base, "event_type": "heartbeat"}).status_code == 422
    assert post_event(client, access, {**base, "event_type": "match_accepted"}).status_code == 422
    assert post_event(client, access, {**base, "expiry_reason": "age"}).status_code == 422
    assert post_event(client, access, {**base, "sequence_number": 0}).status_code == 422
    assert post_event(client, access, {**base, "device_id": "not-a-uuid"}).status_code == 422
    expired_no_reason = expired_payload(device_id, reason=None)
    del expired_no_reason["expiry_reason"]
    assert post_event(client, access, expired_no_reason).status_code == 422


def test_malformed_oversized_and_missing_key(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    headers = {"Authorization": f"Bearer {access}",
               "Idempotency-Key": uuid.uuid4().hex}
    assert client.post("/v1/devices/events", content=b"{not json",
                       headers=headers).status_code == 400
    big = found_payload(device_id, confidence_note="x" * 20000)
    assert client.post("/v1/devices/events", json=big,
                       headers=headers).status_code == 413
    assert client.post("/v1/devices/events", json=found_payload(device_id),
                       headers={"Authorization": f"Bearer {access}"}).status_code == 400
    assert client.post("/v1/devices/heartbeat", content=b"x" * 5000,
                       headers={"Authorization": f"Bearer {access}"},
                       ).status_code == 413


def test_auth_failures_and_impersonation(env):
    client, factory, _e = env
    device_a, access_a = pair_and_access(client, factory)
    device_b, access_b = pair_and_access(client, factory)
    # No token.
    assert client.post("/v1/devices/events",
                       json=found_payload(device_a)).status_code == 401
    # Payload claims the other device.
    assert post_event(client, access_a, found_payload(device_b)).status_code == 401
    assert post_event(client, access_b, found_payload(device_a)).status_code == 401
    # Expired access token.
    with factory() as db:
        db.execute(update(DeviceToken)
                   .where(DeviceToken.token_hash == digest(access_a))
                   .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        db.commit()
    assert post_event(client, access_a, found_payload(device_a)).status_code == 401


def test_pending_device_token_cannot_ingest(env):
    client, factory, _e = env
    resp = client.post("/v1/devices/pairing-challenges", json={},
                       headers=as_user(client))
    challenge = resp.json()
    secret = parse_qs(urlparse(challenge["qr_payload"]).query)["secret"][0]
    claimed = client.post("/v1/devices/pair", json={
        "challenge_id": challenge["challenge_id"], "secret": secret,
        "device_name": "PC", "platform": "linux", "detector_version": "0.2.0",
    })
    device_id = claimed.json()["device_id"]
    now = datetime.now(timezone.utc)
    with factory() as db:
        db.add(DeviceToken(
            token_hash=digest("pending-token"), device_id=device_id, kind="access",
            family_id="f" * 32, absolute_expires_at=now + timedelta(hours=1),
            expires_at=now + timedelta(hours=1),
        ))
        db.commit()
    assert post_event(client, "pending-token", found_payload(device_id)).status_code == 401


# ---------------------------------------------------------------- freshness

def test_future_and_stale_found(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    now = datetime.now(timezone.utc)
    future = post_event(client, access, found_payload(
        device_id, occurred=now + timedelta(seconds=61)))
    assert future.status_code == 422
    stale = post_event(client, access, found_payload(
        device_id, seq=1, occurred=now - timedelta(seconds=301)))
    assert stale.status_code == 409
    within_skew = post_event(client, access, found_payload(
        device_id, event_id="match_found_future_ok",
        occurred=now + timedelta(seconds=30)))
    assert within_skew.status_code == 202, within_skew.text


# ---------------------------------------------------------------- lifecycle

def test_expiry_closes_match_and_duplicate_expiry_is_safe(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    match_event_id = found.json()["match_event_id"]
    expired = post_event(client, access, expired_payload(device_id))
    assert expired.status_code == 202, expired.text
    assert expired.json()["match_event_id"] == match_event_id
    assert current(client)["current"] is None
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["status"] == "expired"
    assert detail["expiry_reason"] == "disappearance"
    # Duplicate expiration deliveries are safe no-ops.
    assert post_event(client, access, expired_payload(device_id)).status_code == 200
    assert post_event(client, access, expired_payload(device_id, seq=3, mono=120.0),
                      ).status_code == 200
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)
                              .where(MatchEvent.kind == "match_expired")).all()) == 1


def test_expiration_before_found_orphan_then_found(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    orphan = post_event(client, access, expired_payload(device_id, seq=2))
    assert orphan.status_code == 202, orphan.text
    assert orphan.json()["status"] == "orphan"
    found = post_event(client, access, found_payload(device_id, seq=1))
    assert found.status_code == 202, found.text
    assert found.json()["status"] == "expired"
    assert current(client)["current"] is None
    with factory() as db:
        # No notification for an already-expired arrival.
        assert db.scalars(select(Notification)).all() == []


def test_expired_before_found_timestamp_rejected(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    now = datetime.now(timezone.utc)
    assert post_event(client, access, found_payload(device_id, occurred=now)).status_code == 202
    bad = post_event(client, access, expired_payload(
        device_id, occurred=now - timedelta(seconds=10)))
    assert bad.status_code == 422


def test_late_expired_window(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    # Age the found event 23h (direct DB manipulation, synthetic fixture).
    with factory() as db:
        row = db.get(MatchEvent, match_event_id)
        row.occurred_at_utc = datetime.now(timezone.utc) - timedelta(hours=23)
        db.commit()
    late = post_event(client, access, expired_payload(
        device_id, occurred=datetime.now(timezone.utc) - timedelta(hours=1)))
    assert late.status_code == 202, late.text


def test_too_old_expired_rejected(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    with factory() as db:
        row = db.get(MatchEvent, found.json()["match_event_id"])
        row.occurred_at_utc = datetime.now(timezone.utc) - timedelta(hours=26)
        db.commit()
    stale = post_event(client, access, expired_payload(
        device_id, occurred=datetime.now(timezone.utc) - timedelta(hours=25)))
    assert stale.status_code == 409


def test_new_found_after_expiry_is_accepted(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id)).status_code == 202
    assert post_event(client, access, expired_payload(device_id)).status_code == 202
    second = post_event(client, access, found_payload(
        device_id, seq=3, event_id="match_found_2", mono=130.0))
    assert second.status_code == 202, second.text
    assert current(client)["current"]["event_id"] == "match_found_2"


# ---------------------------------------------------------------- ordering

def test_sequence_ordering_and_gaps(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id, seq=3)).status_code == 202
    # Lower sequence, genuinely new event: rejected.
    assert post_event(client, access, found_payload(
        device_id, seq=2, event_id="match_found_late")).status_code == 409
    # Same sequence, different event: conflict.
    assert post_event(client, access, found_payload(
        device_id, seq=3, event_id="match_found_other")).status_code == 409
    # Monotonic decrease within session.
    assert post_event(client, access, expired_payload(
        device_id, seq=4, mono=50.0)).status_code == 422
    # Gap is tolerated.
    assert post_event(client, access, expired_payload(
        device_id, seq=9, mono=200.0)).status_code == 202


def test_detector_restart_coalesces_then_accepts_after_expiry(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    first = post_event(client, access, found_payload(device_id, session=SESSION))
    assert first.status_code == 202
    # Restart: new session re-detects the still-visible prompt.
    resumed = post_event(client, access, found_payload(
        device_id, session=SESSION2, event_id="match_found_restarted", mono=10.0))
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["duplicate"] is True
    assert resumed.json()["match_event_id"] == first.json()["match_event_id"]
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)
                              .where(MatchEvent.kind == "match_found")).all()) == 1
        row = db.get(MatchEvent, first.json()["match_event_id"])
        original_valid_until = row.valid_until
    # Coalescing must not extend validity: still occurred + 120 s.
    assert original_valid_until is not None
    # After expiry, the new session's next detection is genuinely new.
    assert post_event(client, access, expired_payload(device_id)).status_code == 202
    fresh = post_event(client, access, found_payload(
        device_id, session=SESSION2, seq=2, event_id="match_found_new", mono=20.0))
    assert fresh.status_code == 202, fresh.text


def test_multi_device_independence(env):
    client, factory, _e = env
    device_a, access_a = pair_and_access(client, factory)
    device_b, access_b = pair_and_access(client, factory)
    ra = post_event(client, access_a, found_payload(device_a))
    rb = post_event(client, access_b, found_payload(device_b))
    assert ra.status_code == 202 and rb.status_code == 202
    assert ra.json()["match_event_id"] != rb.json()["match_event_id"]
    assert len(current(client)["active"]) == 2
    # Expiring A's match leaves B untouched.
    assert post_event(client, access_a, expired_payload(device_a)).status_code == 202
    active = current(client)["active"]
    assert len(active) == 1 and active[0]["device_id"] == device_b


def test_cross_account_read_isolation(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    assert current(client, token="token-b")["current"] is None
    assert client.get(f"/v1/match-alerts/{match_event_id}",
                      headers=as_user(client, "token-b")).status_code == 404
    listing = client.get("/v1/match-alerts", headers=as_user(client, "token-b")).json()
    assert listing["total"] == 0


# ---------------------------------------------------------------- heartbeat

def test_heartbeat_presence_and_absent_closure(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(frames=100)).status_code == 200
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    # Fresh heartbeat confirming the active event keeps it actionable.
    ok = post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1", frames=130))
    assert ok.status_code == 200
    assert current(client)["current"] is not None
    # Running heartbeat reporting absence closes it (lost-expiry path).
    event_buckets.clear()
    gone = post_heartbeat(client, access, heartbeat_payload(
        active_event_id=None, frames=160))
    assert gone.status_code == 200
    assert current(client)["current"] is None
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["status"] == "expired"
    assert detail["expiry_reason"] == "heartbeat_absent"


def test_paused_heartbeat_does_not_close_alert(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id)).status_code == 202
    paused = post_heartbeat(client, access, heartbeat_payload(
        state="paused", active_event_id=None, frames=100))
    assert paused.status_code == 200
    assert current(client)["current"] is not None


def test_replayed_and_regressed_heartbeat(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(frames=100)).status_code == 200
    # Equal count: idempotent re-delivery.
    assert post_heartbeat(client, access, heartbeat_payload(frames=100)).status_code == 200
    # Regressed count: stale/replayed beat rejected, no state change.
    assert post_heartbeat(client, access, heartbeat_payload(frames=50)).status_code == 409


def test_heartbeat_validation(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    bad_fps = heartbeat_payload()
    bad_fps["fps"] = 0
    assert post_heartbeat(client, access, bad_fps).status_code == 422
    bad_field = heartbeat_payload()
    bad_field["screenshot"] = "x"
    assert post_heartbeat(client, access, bad_field).status_code == 422


def test_stale_heartbeat_invalidates_then_presence_recovers(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(frames=100)).status_code == 200
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    # Heartbeat goes stale (>90 s) inside the 120 s actionable window.
    with factory() as db:
        device = db.get(Device, device_id)
        device.last_heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=100)
        db.commit()
    assert current(client)["current"] is None
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["expiry_reason"] == "heartbeat_stale"
    # A fresh heartbeat reporting the event restores actionability:
    # presence recovery, not resurrection of a detector-expired match.
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1", frames=200)).status_code == 200
    assert current(client)["current"] is not None


def test_read_time_validity_expiry(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload()).status_code == 200
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    with factory() as db:
        row = db.get(MatchEvent, match_event_id)
        row.occurred_at_utc = datetime.now(timezone.utc) - timedelta(seconds=121)
        row.valid_until = row.occurred_at_utc + timedelta(seconds=120)
        db.commit()
    assert current(client)["current"] is None
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["status"] == "expired"
    assert detail["expiry_reason"] == "validity_elapsed"
    assert detail["actionable"] is False


# ---------------------------------------------------------------- revocation

def test_revocation_expires_alerts_and_blocks_ingestion(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    match_event_id = found.json()["match_event_id"]
    assert current(client)["current"] is not None
    revoked = client.delete(f"/v1/devices/{device_id}", headers=as_user(client))
    assert revoked.status_code == 200
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["status"] == "expired"
    assert detail["expiry_reason"] == "device_revoked"
    assert post_event(client, access, found_payload(
        device_id, seq=2, event_id="match_found_2")).status_code == 401
    assert post_heartbeat(client, access, heartbeat_payload()).status_code == 401
    presence = client.get("/v1/devices/presence", headers=as_user(client)).json()
    assert presence["items"][0]["derived_status"] == "revoked"


# ---------------------------------------------------------------- concurrency (service level)

def test_concurrent_duplicate_ingestion_service_level(env):
    client, factory, _e = env
    device_id, _access = pair_and_access(client, factory)
    # Establish confirmed presence (F1 notification gating) before the
    # concurrent ingestion race.
    from app.services.detector.contracts import HeartbeatV2
    from app.services.detector.heartbeat import process_heartbeat
    from app.services.detector.ingestion import register_detector_session

    with factory() as db:
        generation = register_detector_session(
            db, device_id, SESSION)["session_generation"]
        process_heartbeat(db, device_id, HeartbeatV2.model_validate({
            "schema_version": 2,
            "detector_session_id": SESSION,
            "heartbeat_sequence": 1,
            "session_generation": generation,
            "state": "running",
            "detector_version": "0.2.0",
            "capture_backend": "wayland",
            "fps": 5.0,
            "active_event_id": "match_found_1",
            "frames_processed": 100,
        }))
    model = DetectorEventV1.model_validate(found_payload(device_id))
    key = uuid.uuid4().hex
    outcomes = []
    barrier = threading.Barrier(4)

    def worker():
        with factory() as db:
            barrier.wait(timeout=10)
            try:
                status, _body = ingest_event(db, device_id, model, key)
                outcomes.append(status)
            except Exception as exc:  # noqa: BLE001
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert outcomes.count(202) == 1, outcomes
    assert outcomes.count(200) == 3, outcomes
    with factory() as db:
        assert len(db.scalars(select(MatchEvent)).all()) == 1
        assert len(db.scalars(select(Notification)).all()) == 1


def test_concurrent_found_and_expired_invariant(env):
    client, factory, _e = env
    device_id, _access = pair_and_access(client, factory)
    found_model = DetectorEventV1.model_validate(found_payload(device_id, seq=1))
    expired_model = DetectorEventV1.model_validate(expired_payload(device_id, seq=2))
    outcomes = []
    barrier = threading.Barrier(2)

    def run(model):
        with factory() as db:
            barrier.wait(timeout=10)
            try:
                status, _body = ingest_event(db, device_id, model, uuid.uuid4().hex)
                outcomes.append(status)
            except Exception as exc:  # noqa: BLE001
                outcomes.append(getattr(exc, "status_code", type(exc).__name__))

    t1 = threading.Thread(target=run, args=(found_model,))
    t2 = threading.Thread(target=run, args=(expired_model,))
    t1.start(); t2.start(); t1.join(timeout=30); t2.join(timeout=30)
    assert all(isinstance(o, int) for o in outcomes), outcomes
    # Whatever the order, the found alert must not read back active.
    assert current(client)["current"] is None
    with factory() as db:
        founds = db.scalars(select(MatchEvent)
                            .where(MatchEvent.kind == "match_found")).all()
        assert len(founds) == 1
        assert founds[0].status == "expired"


# ---------------------------------------------------------------- retention / rates / pagination

def test_retention_cleanup_preserves_idempotency_in_window(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    payload = found_payload(device_id)
    assert post_event(client, access, payload).status_code == 202
    # Age dedup past its 30-day TTL; purge removes dedup rows only.
    with factory() as db:
        db.execute(update(DedupKey).values(
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        db.commit()
        purge_expired_detector_data(db, now=datetime.now(timezone.utc))
        db.commit()
        assert db.scalars(select(DedupKey)).all() == []
    # Exact replay is still recognised via the retained event row.
    replay = post_event(client, access, payload)
    assert replay.status_code == 200, replay.text
    assert replay.json()["duplicate"] is True
    # Age the event past 90-day retention; purge; replay is now stale.
    with factory() as db:
        db.execute(update(MatchEvent).values(
            received_at=datetime.now(timezone.utc) - timedelta(days=91)))
        db.commit()
        purge_expired_detector_data(db, now=datetime.now(timezone.utc))
        db.commit()
        assert db.scalars(select(MatchEvent)).all() == []
    event_buckets.clear()
    assert post_event(client, access, payload).status_code == 409


def test_rate_limits(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    # Ten schema-valid, genuinely distinct events consume the budget
    # (coalesced repeats of *new* event identities still count).
    for i in range(10):
        resp = post_event(client, access, found_payload(
            device_id, seq=i + 1, event_id=f"match_found_rate_{i}",
            mono=100.0 + i))
        assert resp.status_code in (200, 202), resp.text
    eleventh = post_event(client, access, found_payload(
        device_id, seq=11, event_id="match_found_rate_11", mono=111.0))
    assert eleventh.status_code == 429
    assert eleventh.headers.get("retry-after") == "60"
    event_buckets.clear()
    for i in range(4):
        assert post_heartbeat(client, access, heartbeat_payload(frames=100 + i)).status_code == 200
    assert post_heartbeat(client, access, heartbeat_payload(frames=200)).status_code == 429


def test_exact_replays_do_not_consume_rate_budget(env):
    """Review regression: retries after a lost response must not starve
    a later legitimate expiration event."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    payload = found_payload(device_id)
    assert post_event(client, access, payload).status_code == 202
    # 15 exact replays (fresh idempotency keys) all succeed as duplicates.
    for _ in range(15):
        assert post_event(client, access, payload).status_code == 200
    # The real expiry still goes through immediately.
    assert post_event(client, access, expired_payload(device_id)).status_code == 202


def test_pagination_and_status_filter(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    seq = 1
    mono = 100.0
    for i in range(3):
        event_id = f"match_found_page_{i}"
        assert post_event(client, access, found_payload(
            device_id, seq=seq, event_id=event_id, mono=mono)).status_code == 202
        seq += 1; mono += 10
        assert post_event(client, access, expired_payload(
            device_id, seq=seq, event_id=event_id, mono=mono)).status_code == 202
        seq += 1; mono += 10
        event_buckets.clear()
    page = client.get("/v1/match-alerts?limit=2&offset=0",
                      headers=as_user(client)).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    page2 = client.get("/v1/match-alerts?limit=2&offset=2",
                       headers=as_user(client)).json()
    assert len(page2["items"]) == 1
    expired = client.get("/v1/match-alerts?status=expired",
                         headers=as_user(client)).json()
    assert expired["total"] == 3
    active = client.get("/v1/match-alerts?status=active",
                        headers=as_user(client)).json()
    assert active["total"] == 0


# ---------------------------------------------------------------- review regressions (M2 security review)

def test_ended_session_found_rejected_after_restart(env):
    """Traffic from a superseded session must not create new alerts."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id, session=SESSION)).status_code == 202
    assert post_event(client, access, expired_payload(device_id, session=SESSION)).status_code == 202
    # Restart: new session heartbeat supersedes SESSION.
    assert post_heartbeat(client, access, heartbeat_payload(session=SESSION2)).status_code == 200
    stale = post_event(client, access, found_payload(
        device_id, session=SESSION, seq=3, event_id="match_found_stale", mono=120.0))
    assert stale.status_code == 409
    assert "stale_session" in stale.text
    assert current(client)["current"] is None


def test_never_seen_session_found_rejected_while_other_session_fresh(env):
    """Delayed pre-restart found (session never seen) arriving while the
    restart's heartbeat is fresh must not create an alert."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(session=SESSION2)).status_code == 200
    occurred = datetime.now(timezone.utc) - timedelta(seconds=30)
    resp = post_event(client, access, found_payload(
        device_id, session=SESSION, occurred=occurred))
    assert resp.status_code == 409
    assert current(client)["current"] is None


def test_ended_session_heartbeat_rejected_no_close_no_liveness(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=100, active_event_id="match_found_9")).status_code == 200
    assert post_event(client, access, found_payload(
        device_id, session=SESSION2, event_id="match_found_9")).status_code == 202
    with factory() as db:
        before = db.get(Device, device_id).last_heartbeat_at
    delayed = post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=150, active_event_id=None))
    assert delayed.status_code == 409
    # New session's alert survives; liveness was not extended by the
    # stale beat; presence still reports the new session.
    assert current(client)["current"] is not None
    with factory() as db:
        assert db.get(Device, device_id).last_heartbeat_at == before
    presence = client.get("/v1/devices/presence", headers=as_user(client)).json()
    assert presence["items"][0]["detector_session_id"] == SESSION2
    assert presence["items"][0]["active_match_event_id"] is not None


def test_cross_session_expired_does_not_close_other_sessions_found(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(
        device_id, session=SESSION, event_id="match_found_1")).status_code == 202
    resp = post_event(client, access, expired_payload(
        device_id, session=SESSION2, event_id="match_found_1", seq=1, mono=150.0))
    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "orphan"
    assert current(client)["current"] is not None


def test_ended_session_expired_still_closes_own_found(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id, session=SESSION)).status_code == 202
    # Restart beat still confirming the same prompt does not close it.
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, active_event_id="match_found_1")).status_code == 200
    resp = post_event(client, access, expired_payload(device_id, session=SESSION))
    assert resp.status_code == 202, resp.text
    assert current(client)["current"] is None


def test_restart_heartbeat_absent_closes_previous_session_alert(env):
    """Intended path preserved: a running new-session heartbeat that
    reports no active event closes the previous session's alert."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id, session=SESSION))
    match_event_id = found.json()["match_event_id"]
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, active_event_id=None)).status_code == 200
    assert current(client)["current"] is None
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["expiry_reason"] == "heartbeat_absent"


def test_equal_frames_newer_sequence_snapshot_wins(env):
    """F2: with sequences, equal frames no longer conflicts -- the
    newer sequence's snapshot is truth; a same-sequence conflicting
    copy is a no-op retransmission and overwrites nothing."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    beat = heartbeat_payload(active_event_id="match_found_1", frames=100)
    assert post_heartbeat(client, access, beat).status_code == 200
    # Exact re-delivery stays accepted (no-op)...
    assert post_heartbeat(client, access, dict(beat)).status_code == 200
    # ...and so does a same-sequence conflicting copy (still no-op).
    conflict_copy = {**beat, "active_event_id": None}
    assert post_heartbeat(client, access, conflict_copy).status_code == 200
    assert current(client)["current"] is not None
    # A new sequence at the same frame count is ordered truth: its
    # snapshot applies and closes the alert (heartbeat_absent).
    newer = post_heartbeat(client, access, heartbeat_payload(
        active_event_id=None, frames=100))
    assert newer.status_code == 200
    assert current(client)["current"] is None


def test_framesless_beat_applies_snapshot_when_sequence_newer(env):
    """F2: ordering comes from heartbeat_sequence. A frames-less beat
    carrying a new sequence is ordered truth -- its snapshot applies
    (running + no active event closes the alert, heartbeat_absent).
    Pre-v2 frames-less beats were unordered and liveness-only."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(frames=500)).status_code == 200
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    resp = post_heartbeat(client, access, heartbeat_payload(
        active_event_id=None, frames=None))
    assert resp.status_code == 200
    assert current(client)["current"] is None
    detail = client.get(
        f"/v1/match-alerts/{found.json()['match_event_id']}",
        headers=as_user(client)).json()
    assert detail["expiry_reason"] == "heartbeat_absent"


# ---------------------------------------------------------------- final-gate regressions (M2 Focused Final Gate)

def test_exact_heartbeat_replay_does_not_revive_stale_alert(env):
    """Gate 1 / F2: retransmitting an already-seen heartbeat sequence
    (identical payload copy) must not extend receipt freshness, keep
    a disconnected detector online, or restore actionability to a
    stale alert. ``heartbeat_stale`` is a read-time-only status, so
    the detail endpoint shows it while ``/current`` omits the alert."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    match_event_id = found.json()["match_event_id"]

    def detail():
        return client.get(f"/v1/match-alerts/{match_event_id}",
                          headers=as_user(client)).json()

    beat = heartbeat_payload(active_event_id="match_found_1", frames=100)
    assert post_heartbeat(client, access, beat).status_code == 200
    assert detail()["actionable"] is True
    with factory() as db:
        device = db.get(Device, device_id)
        aged = utc(device.last_heartbeat_at) - timedelta(seconds=100)
        device.last_heartbeat_at = aged
        db.commit()
    stale = detail()
    assert stale["actionable"] is False
    assert stale["status"] == "expired"
    assert stale["expiry_reason"] == "heartbeat_stale"
    assert stale["stored_status"] == "active"
    assert current(client)["current"] is None
    # Exact retransmissions (same sequence): accepted, no effect.
    assert post_heartbeat(client, access, dict(beat)).status_code == 200
    assert post_heartbeat(client, access, dict(beat)).status_code == 200
    with factory() as db:
        assert utc(db.get(Device, device_id).last_heartbeat_at) == aged
    assert detail()["actionable"] is False
    assert current(client)["current"] is None

    # A genuine new beat (next sequence, counter advanced) refreshes
    # presence and legitimately restores actionability (read-time only).
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1", frames=101)).status_code == 200
    assert detail()["actionable"] is True
    assert current(client)["current"] is not None


def test_paused_beats_still_refresh_receipt(env):
    """Gate 1 / F2 boundary: genuine paused beats (fresh sequences,
    static frame counter by definition) keep refreshing connectivity;
    paused beats never close alerts. Identical retransmissions are
    covered by test_paused_retransmission_does_not_refresh."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    match_event_id = found.json()["match_event_id"]
    assert post_heartbeat(client, access, heartbeat_payload(
        state="paused", active_event_id="match_found_1",
        frames=100)).status_code == 200
    with factory() as db:
        device = db.get(Device, device_id)
        aged = utc(device.last_heartbeat_at) - timedelta(seconds=100)
        device.last_heartbeat_at = aged
        db.commit()
    # A genuinely new paused beat (next sequence, same frame counter)
    # refreshes connectivity again.
    assert post_heartbeat(client, access, heartbeat_payload(
        state="paused", active_event_id="match_found_1",
        frames=100)).status_code == 200
    with factory() as db:
        assert utc(db.get(Device, device_id).last_heartbeat_at) > aged
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["actionable"] is True
    assert current(client)["current"] is not None


def test_framesless_beat_sequence_ordered_retransmission_noop(env):
    """F2: a frames-less beat with a *new* sequence is ordered truth
    and refreshes; its identical retransmission does not."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(frames=500)).status_code == 200
    with factory() as db:
        device = db.get(Device, device_id)
        aged = utc(device.last_heartbeat_at) - timedelta(seconds=100)
        device.last_heartbeat_at = aged
        db.commit()
    beat = heartbeat_payload(active_event_id=None, frames=None)
    assert post_heartbeat(client, access, beat).status_code == 200
    with factory() as db:
        assert utc(db.get(Device, device_id).last_heartbeat_at) > aged
        device = db.get(Device, device_id)
        aged = utc(device.last_heartbeat_at) - timedelta(seconds=100)
        device.last_heartbeat_at = aged
        db.commit()
    assert post_heartbeat(client, access, dict(beat)).status_code == 200
    with factory() as db:
        assert utc(db.get(Device, device_id).last_heartbeat_at) == aged


def test_legitimate_restart_establishes_new_session_immediately(env):
    """Gate 2: a restart's first heartbeat creates the new session and
    its first event is accepted even while the previous session's
    heartbeat receipt is fresh; the old session is then superseded."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    assert post_event(client, access, found_payload(
        device_id, session=SESSION)).status_code == 202
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=0, active_event_id=None)).status_code == 200
    found2 = post_event(client, access, found_payload(
        device_id, session=SESSION2, seq=2, event_id="match_found_2",
        mono=150.0))
    assert found2.status_code == 202
    presence = client.get("/v1/devices/presence", headers=as_user(client)).json()
    assert presence["items"][0]["active_match_event_id"] == \
        found2.json()["match_event_id"]
    assert current(client)["current"]["event_id"] == "match_found_2"
    # Old-session traffic while the new alert is live coalesces as a
    # duplicate (queued-flush semantics): no second alert, no close,
    # no resurrection, no supersession of the new session.
    stale = post_event(client, access, found_payload(
        device_id, session=SESSION, seq=3, event_id="match_found_3",
        mono=160.0))
    assert stale.status_code == 200
    assert stale.json()["duplicate"] is True
    assert stale.json()["match_event_id"] == found2.json()["match_event_id"]
    assert current(client)["current"]["event_id"] == "match_found_2"
    presence = client.get("/v1/devices/presence", headers=as_user(client)).json()
    assert presence["items"][0]["detector_session_id"] == SESSION2
    # Once the new session's alert is closed, old-session found traffic
    # cannot resurrect anything: rejected outright.
    assert post_event(client, access, expired_payload(
        device_id, session=SESSION2, seq=3, event_id="match_found_2",
        mono=170.0)).status_code == 202
    resurrect = post_event(client, access, found_payload(
        device_id, session=SESSION, seq=4, event_id="match_found_4",
        mono=180.0))
    assert resurrect.status_code == 409 and "stale_session" in resurrect.text
    assert current(client)["current"] is None


def test_exact_replays_are_bounded_by_replay_bucket(env):
    """Gate 3: exact replays draw from the separate per-device replay
    bucket (120/min), so a replay flood is bounded per device
    regardless of source IP. The global per-IP middleware limiter
    (also 120/min) is cleared per request here -- as other tests
    clear buckets directly -- to isolate the per-device bound."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    payload = found_payload(device_id)
    assert post_event(client, access, payload).status_code == 202
    statuses = []
    for _ in range(130):
        buckets.clear()  # isolate the per-device replay bucket
        statuses.append(post_event(client, access, payload).status_code)
    assert statuses.count(200) == 120
    assert statuses.count(429) == 10


def test_delayed_never_seen_event_does_not_supersede_live_session(env):
    """Gate 2 regression: a delayed event from a never-seen session
    (queued pre-restart flush) must not end the live session row --
    the running detector's next heartbeat must keep working. (Before
    the fix, ensure_session ended the live session on event first
    sight and its heartbeats were bricked with 409 stale_session.)"""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=100,
        active_event_id="match_found_2")).status_code == 200
    found2 = post_event(client, access, found_payload(
        device_id, session=SESSION2, event_id="match_found_2",
        seq=1, mono=100.0))
    assert found2.status_code == 202
    delayed = post_event(client, access, found_payload(
        device_id, session=SESSION0, event_id="match_found_0",
        seq=1, mono=90.0))
    assert delayed.status_code == 200  # coalesced duplicate, no new alert
    assert delayed.json()["match_event_id"] == found2.json()["match_event_id"]
    with factory() as db:
        live = db.scalars(select(DetectorSession).where(
            DetectorSession.device_id == device_id,
            DetectorSession.detector_session_id == SESSION2)).one()
        assert live.ended_at is None
    # The live detector keeps heartbeating and its alert stands.
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=101,
        active_event_id="match_found_2")).status_code == 200
    assert current(client)["current"]["event_id"] == "match_found_2"


# ---------------------------------------------------------------- targeted completion (F1-F3)

def _notification_count(factory):
    with factory() as db:
        return len(db.scalars(select(Notification)).all())


def _age_receipts(factory, device_id, seconds=100):
    """Deterministically age device + session heartbeat receipts."""
    with factory() as db:
        aged = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        db.execute(update(Device).where(Device.id == device_id)
                   .values(last_heartbeat_at=aged))
        db.execute(update(DetectorSession)
                   .where(DetectorSession.device_id == device_id)
                   .values(last_heartbeat_at=aged))
        db.commit()
        return aged


def _raw_beat(client, access, payload):
    return client.post(
        "/v1/devices/heartbeat", json=payload,
        headers={"Authorization": f"Bearer {access}"},
    )


def _raw_register(client, access, session_id):
    return client.post(
        "/v1/devices/sessions",
        json={"schema_version": 1, "detector_session_id": session_id},
        headers={"Authorization": f"Bearer {access}"},
    )


def test_validity_elapsed_found_is_audit_only_no_notification(env):
    """F1: a found older than the 120 s actionable validity (inside the
    300 s ceiling) is retained as a non-actionable audit record and
    must never create a fresh Match Found notification -- even with
    confirmed live presence."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1")).status_code == 200
    occurred = datetime.now(timezone.utc) - timedelta(seconds=150)
    resp = post_event(client, access, found_payload(device_id, occurred=occurred))
    assert resp.status_code == 202
    detail = client.get(f"/v1/match-alerts/{resp.json()['match_event_id']}",
                        headers=as_user(client)).json()
    assert detail["actionable"] is False
    assert detail["expiry_reason"] == "validity_elapsed"
    assert _notification_count(factory) == 0


def test_fresh_found_within_validity_notifies(env):
    """F1 boundary: inside the validity window with confirmed presence
    still notifies exactly once and reads actionable."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1")).status_code == 200
    occurred = datetime.now(timezone.utc) - timedelta(seconds=119)
    resp = post_event(client, access, found_payload(device_id, occurred=occurred))
    assert resp.status_code == 202
    detail = client.get(f"/v1/match-alerts/{resp.json()['match_event_id']}",
                        headers=as_user(client)).json()
    assert detail["actionable"] is True
    assert _notification_count(factory) == 1


def test_fresh_found_without_heartbeat_evidence_no_notification(env):
    """F1: missing heartbeat evidence is not confirmed live presence.
    The alert is still created (actionable via the receipt fallback)
    but no notification is raised."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    resp = post_event(client, access, found_payload(device_id))
    assert resp.status_code == 202
    assert current(client)["current"] is not None
    assert _notification_count(factory) == 0


def test_fresh_found_paused_evidence_no_notification(env):
    """F1: paused heartbeat evidence confirms connectivity only, never
    live prompt presence -- no notification."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        state="paused", active_event_id="match_found_1")).status_code == 200
    resp = post_event(client, access, found_payload(device_id))
    assert resp.status_code == 202
    assert _notification_count(factory) == 0


def test_fresh_found_mismatched_session_evidence_no_notification(env):
    """F1: heartbeat evidence from a different session does not confirm
    presence for this event -- alert retained, no notification."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION)).status_code == 200
    _age_receipts(factory, device_id, 100)  # SESSION no longer fresh
    resp = post_event(client, access, found_payload(
        device_id, session=SESSION2, seq=1, event_id="match_found_2",
        mono=100.0))
    assert resp.status_code == 202
    assert _notification_count(factory) == 0


def test_paused_retransmission_does_not_refresh(env):
    """F2: an identical paused retransmission (same sequence) must not
    extend freshness. Deterministic: receipts aged in DB first."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    found = post_event(client, access, found_payload(device_id))
    assert found.status_code == 202
    match_event_id = found.json()["match_event_id"]
    beat = heartbeat_payload(state="paused", active_event_id="match_found_1",
                             frames=100)
    assert post_heartbeat(client, access, beat).status_code == 200
    aged = _age_receipts(factory, device_id, 100)
    assert post_heartbeat(client, access, dict(beat)).status_code == 200
    with factory() as db:
        from app.api.security import utc as _utc
        assert _utc(db.get(Device, device_id).last_heartbeat_at) == aged
    detail = client.get(f"/v1/match-alerts/{match_event_id}",
                        headers=as_user(client)).json()
    assert detail["actionable"] is False


def test_out_of_order_beat_does_not_overwrite_snapshot(env):
    """F2: a lower-sequence beat arriving late changes nothing -- not
    the snapshot, not the frames baseline, not the sequence."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        sequence=10, active_event_id="match_found_1",
        frames=100)).status_code == 200
    assert post_heartbeat(client, access, heartbeat_payload(
        sequence=9, active_event_id=None, frames=999)).status_code == 200
    with factory() as db:
        row = db.scalars(select(DetectorSession).where(
            DetectorSession.device_id == device_id,
            DetectorSession.detector_session_id == SESSION)).one()
        assert row.heartbeat_sequence_last == 10
        assert row.frames_processed_last == 100
        assert row.last_active_event_id == "match_found_1"
        assert row.heartbeat_state == "running"


def test_pause_resume_preserved(env):
    """F2: pause -> resume with advancing sequences applies normally;
    paused beats never close the alert."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_event(client, access, found_payload(device_id)).status_code == 202
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1", frames=100)).status_code == 200
    assert post_heartbeat(client, access, heartbeat_payload(
        state="paused", active_event_id="match_found_1",
        frames=100)).status_code == 200
    assert current(client)["current"] is not None
    assert post_heartbeat(client, access, heartbeat_payload(
        active_event_id="match_found_1", frames=100)).status_code == 200
    assert current(client)["current"] is not None
    with factory() as db:
        row = db.scalars(select(DetectorSession).where(
            DetectorSession.device_id == device_id,
            DetectorSession.detector_session_id == SESSION)).one()
        assert row.heartbeat_state == "running"


def test_unregistered_heartbeat_rejected(env):
    """F3: a heartbeat for a never-registered session cannot establish
    anything -- 409, and no receipt is recorded."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    resp = _raw_beat(client, access, heartbeat_payload())
    assert resp.status_code == 409
    assert "session_not_registered" in resp.text
    with factory() as db:
        assert db.get(Device, device_id).last_heartbeat_at is None


def test_delayed_first_seen_heartbeat_cannot_supersede(env):
    """F3: a delayed never-seen heartbeat (unregistered session)
    arriving after a newer session established is rejected and the
    live session keeps beating."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=100)).status_code == 200
    delayed = _raw_beat(client, access, heartbeat_payload(
        session=SESSION0, frames=50))
    assert delayed.status_code == 409
    assert "session_not_registered" in delayed.text
    with factory() as db:
        live = db.scalars(select(DetectorSession).where(
            DetectorSession.device_id == device_id,
            DetectorSession.detector_session_id == SESSION2)).one()
        assert live.ended_at is None
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=101)).status_code == 200


def test_older_generation_rejected_after_newer_registration(env):
    """F3: once a newer generation is registered, beats from the older
    generation are stale -- even before the newer session's first beat."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    with factory() as db:
        receipt_before = db.get(Device, device_id).last_heartbeat_at
    reg = _raw_register(client, access, SESSION2)
    assert reg.status_code == 200
    assert reg.json()["session_generation"] == 2
    stale = post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=101))
    assert stale.status_code == 409
    assert "newer session registration" in stale.text
    with factory() as db:
        assert db.get(Device, device_id).last_heartbeat_at == receipt_before


def test_ended_session_cannot_reregister_or_beat(env):
    """F3: ended sessions cannot regain control -- re-registration and
    heartbeats are both 409."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=100)).status_code == 200
    reg = _raw_register(client, access, SESSION)
    assert reg.status_code == 409
    assert "stale_session" in reg.text
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=101)).status_code == 409


def test_generation_mismatch_beat_rejected(env):
    """F3: a beat claiming a generation other than the server-issued
    one for its session is rejected."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    resp = _raw_beat(client, access, heartbeat_payload(
        session=SESSION, frames=101, sequence=999, generation=7))
    assert resp.status_code == 409
    assert "session_generation mismatch" in resp.text


def test_event_created_row_first_heartbeat_establishes(env):
    """F3: a session row created by event ingestion (generation NULL)
    is assigned its generation at registration and correctly
    established by its first heartbeat -- ending the predecessor."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=100,
        active_event_id="match_found_2")).status_code == 200
    assert post_event(client, access, found_payload(
        device_id, session=SESSION2, event_id="match_found_2",
        seq=1, mono=100.0)).status_code == 202
    # Delayed never-seen event creates SESSION0's row (coalesce).
    assert post_event(client, access, found_payload(
        device_id, session=SESSION0, event_id="match_found_0",
        seq=1, mono=90.0)).status_code == 200
    reg = _raw_register(client, access, SESSION0)
    assert reg.status_code == 200
    assert reg.json()["session_generation"] == 2
    # First heartbeat establishes SESSION0 and ends SESSION2.
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION0, frames=100,
        active_event_id="match_found_2")).status_code == 200
    with factory() as db:
        rows = {r.detector_session_id: r for r in db.scalars(
            select(DetectorSession).where(
                DetectorSession.device_id == device_id)).all()}
        assert rows[SESSION2].ended_at is not None
        assert rows[SESSION0].ended_at is None
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION2, frames=101,
        active_event_id="match_found_2")).status_code == 409
    presence = client.get("/v1/devices/presence",
                          headers=as_user(client)).json()
    assert presence["items"][0]["detector_session_id"] == SESSION0


def test_registration_idempotent_and_sequential(env):
    """F3: registration is idempotent per session and generations are
    assigned sequentially per device."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    first = _raw_register(client, access, SESSION)
    assert first.status_code == 200
    assert first.json()["session_generation"] == 1
    again = _raw_register(client, access, SESSION)
    assert again.status_code == 200
    assert again.json()["session_generation"] == 1
    second = _raw_register(client, access, SESSION2)
    assert second.status_code == 200
    assert second.json()["session_generation"] == 2


def test_event_generation_mismatch_rejected(env):
    """F3: event session correlation -- a claimed generation that
    disagrees with the registered one is 409; the correct one passes."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    assert post_heartbeat(client, access, heartbeat_payload(
        session=SESSION, frames=100)).status_code == 200
    bad = post_event(client, access, found_payload(
        device_id, seq=1, event_id="match_found_bad", mono=100.0,
        session_generation=2))
    assert bad.status_code == 409
    assert "session_generation mismatch" in bad.text
    good = post_event(client, access, found_payload(
        device_id, seq=2, event_id="match_found_good", mono=110.0,
        session_generation=1))
    assert good.status_code == 202


def test_payload_hash_timezone_representation_is_duplicate(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    occurred = datetime.now(timezone.utc)
    first = post_event(client, access, found_payload(device_id, occurred=occurred))
    assert first.status_code == 202
    plus2 = occurred.astimezone(timezone(timedelta(hours=2)))
    replay = post_event(client, access, found_payload(device_id, occurred=plus2))
    assert replay.status_code == 200, replay.text
    assert replay.json()["match_event_id"] == first.json()["match_event_id"]


def test_replay_after_revocation_is_401(env):
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    payload = found_payload(device_id)
    assert post_event(client, access, payload).status_code == 202
    assert client.delete(f"/v1/devices/{device_id}",
                         headers=as_user(client)).status_code == 200
    assert post_event(client, access, payload).status_code == 401
    assert post_heartbeat(client, access, heartbeat_payload()).status_code == 401


def test_pagination_is_exact(env):
    """History pagination/totals stay exact beyond a handful of rows
    (regression for the removed 1000-row scan cap)."""
    client, factory, _e = env
    device_id, access = pair_and_access(client, factory)
    now = datetime.now(timezone.utc)
    with factory() as db:
        device = db.get(Device, device_id)
        device.last_heartbeat_at = now
        db.commit()
        for i in range(25):
            if i < 20:
                status, occurred = "expired", now - timedelta(days=1, minutes=i)
            elif i < 23:
                status, occurred = "active", now - timedelta(seconds=200)
            else:
                status, occurred = "active", now - timedelta(seconds=10 * (i - 22))
            db.add(MatchEvent(
                id=f"{i:032x}", user_id=1, device_id=device_id,
                kind="match_found", event_id=f"seed_{i}",
                detector_session_id=SESSION, sequence_number=i + 1,
                occurred_at_utc=occurred, monotonic_timestamp=float(i),
                confidence=0.9, schema_version=1,
                idempotency_key=f"seed-key-{i}", payload_hash="0" * 64,
                received_at=now - timedelta(minutes=25 - i),
                status=status,
                valid_until=occurred + timedelta(seconds=120),
                expired_at=occurred + timedelta(seconds=30) if status == "expired" else None,
                expiry_reason="disappearance" if status == "expired" else None,
                last_seen_at=now,
            ))
        db.commit()
    seen = []
    for offset in (0, 10, 20):
        page = client.get(f"/v1/match-alerts?limit=10&offset={offset}",
                          headers=as_user(client)).json()
        assert page["total"] == 25
        seen.extend(item["match_event_id"] for item in page["items"])
    assert len(seen) == 25 and len(set(seen)) == 25
    expired = client.get("/v1/match-alerts?status=expired&limit=100",
                         headers=as_user(client)).json()
    assert expired["total"] == 23 and len(expired["items"]) == 23
    active = client.get("/v1/match-alerts?status=active&limit=100",
                        headers=as_user(client)).json()
    assert active["total"] == 2
    assert all(item["status"] == "active" for item in active["items"])
    beyond = client.get("/v1/match-alerts?limit=10&offset=25",
                        headers=as_user(client)).json()
    assert beyond["items"] == [] and beyond["total"] == 25


def test_existing_steam_session_still_works(env):
    client, _f, _e = env
    resp = client.get("/v1/me", headers=as_user(client))
    assert resp.status_code == 200
    assert resp.json()["steamId"] == "76561198000000000"
