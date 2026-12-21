"""HTTP-level security behaviour: CORS allowlist, cookie attributes, and
Steam login state handling (expiry, cookie binding, single-use consumption).
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main as main_module
from app.core.config import settings
from app.main import app, buckets
from app.models.database import Base, LoginState, Session, User, db_session
from app.api.security import digest


@pytest.fixture
def api():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        user = User(steam_id="76561198000000000", nickname="Test")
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

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_cors_allows_configured_origin_only(api):
    client, _factory = api
    allowed = settings.mobile_url
    response = client.get(
        "/v1/capabilities", headers={"Origin": allowed}
    )
    assert response.headers.get("access-control-allow-origin") == allowed
    assert response.headers.get("access-control-allow-credentials") == "true"

    evil = client.get(
        "/v1/capabilities", headers={"Origin": "https://evil.example"}
    )
    assert evil.headers.get("access-control-allow-origin") != "https://evil.example"

    preflight = client.options(
        "/v1/me",
        headers={
            "Origin": allowed,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "content-type, x-csrf-token",
        },
    )
    assert preflight.status_code == 200
    assert "x-csrf-token" in preflight.headers.get(
        "access-control-allow-headers", ""
    ).lower()

    denied = client.options(
        "/v1/me",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "PUT",
        },
    )
    assert denied.status_code != 200
    assert denied.headers.get("access-control-allow-origin") != "https://evil.example"


def _cookie_parts(response, name):
    for header in response.headers.get_list("set-cookie"):
        first = header.split(";", 1)[0]
        if first.startswith(name + "="):
            return [part.strip() for part in header.split(";")]
    return []


def test_login_cookie_secure_only_in_https_mode(api, monkeypatch):
    client, _factory = api
    plain = client.get("/v1/auth/steam", follow_redirects=False)
    assert plain.status_code == 307
    assert "Secure" not in _cookie_parts(plain, "cs2_login")

    monkeypatch.setattr(main_module.settings, "secure_cookies", True)
    secure = client.get("/v1/auth/steam", follow_redirects=False)
    parts = _cookie_parts(secure, "cs2_login")
    assert parts, secure.headers.get_list("set-cookie")
    assert "Secure" in parts
    assert "HttpOnly" in parts
    assert "SameSite=lax" in parts


def _begin_login(client):
    start = client.get("/v1/auth/steam", follow_redirects=False)
    query = parse_qs(urlparse(start.headers["location"]).query)
    state = parse_qs(urlparse(query["openid.return_to"][0]).query)["state"][0]
    return state


def _mock_steam_success(monkeypatch):
    from app.services.steam import auth, profiles

    async def verify(params, return_to):
        return "76561198000000000"

    async def profile(steam_id):
        return {"personaname": "Real Player", "avatarfull": ""}

    monkeypatch.setattr(auth, "verify", verify)
    monkeypatch.setattr(profiles, "profile", profile)


def test_non_ascii_session_token_and_csrf_do_not_raise_type_error(api):
    client, factory = api
    client.cookies.clear()
    with factory() as db:
        user = User(steam_id="76561198000000099")
        db.add(user)
        db.flush()
        db.add(
            Session(
                token_hash=digest("valid-cookie"),
                user_id=user.id,
                csrf="ascii-csrf",
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()

    bad_cookie = client.get(
        "/v1/me",
        headers=[(b"cookie", b"cs2_session=snowman-\xe2\x98\x83")],
    )
    assert bad_cookie.status_code == 401

    # Valid ASCII cookie + non-ASCII latin-1 CSRF header bytes must reach
    # compare_digest via UTF-8 bytes and fail closed with 403 (never TypeError).
    bad_csrf = client.post(
        "/v1/auth/logout",
        headers=[
            (b"cookie", b"cs2_session=valid-cookie"),
            (b"x-csrf-token", b"csrf-\xe2\x98\x83"),
        ],
    )
    assert bad_csrf.status_code == 403
    assert (
        client.get(
            "/v1/me", headers={"Cookie": "cs2_session=valid-cookie"}
        ).status_code
        == 200
    )


def test_session_cookie_secure_in_https_mode(api, monkeypatch):
    client, _factory = api
    monkeypatch.setattr(main_module.settings, "secure_cookies", True)
    _mock_steam_success(monkeypatch)
    state = _begin_login(client)
    # The test transport is plain HTTP, so httpx will not replay a Secure
    # cookie automatically the way an HTTPS browser would. Set it manually
    # to exercise the callback itself.
    client.cookies.set("cs2_login", state)
    response = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    assert response.status_code == 307
    parts = _cookie_parts(response, "cs2_session")
    assert parts, response.headers.get_list("set-cookie")
    assert "Secure" in parts
    assert "HttpOnly" in parts
    assert "SameSite=lax" in parts


def _assert_login_failure_redirect(response, reason):
    assert response.status_code == 307
    target = urlparse(response.headers["location"])
    assert target.netloc == urlparse(settings.mobile_url).netloc
    assert target.path == "/welcome"
    assert parse_qs(target.query) == {"auth_error": [reason]}
    cookie_headers = response.headers.get_list("set-cookie")
    assert not any(line.startswith("cs2_session=") for line in cookie_headers)


def test_steam_callback_rejects_expired_state(api):
    client, factory = api
    with factory() as db:
        db.add(
            LoginState(
                token_hash=digest("expired-state"),
                expires=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
        )
        db.commit()
    client.cookies.set("cs2_login", "expired-state")
    response = client.get(
        "/v1/auth/steam/callback?state=expired-state", follow_redirects=False
    )
    _assert_login_failure_redirect(response, "expired")
    assert client.get("/v1/me").status_code == 401
    with factory() as db:
        assert db.get(LoginState, digest("expired-state")) is None


def test_steam_callback_rejects_cookie_mismatch_without_consuming_victim_state(api):
    client, factory = api
    state = _begin_login(client)
    client.cookies.set("cs2_login", "tampered-value")
    response = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    _assert_login_failure_redirect(response, "invalid")
    # A cross-site/mismatched link must neither consume the real in-flight login
    # state nor clear the browser's real login-state cookie.
    assert _cookie_parts(response, "cs2_login") == []
    with factory() as db:
        assert db.get(LoginState, digest(state)) is not None
    assert client.get("/v1/me").status_code == 401


def test_steam_callback_handles_non_ascii_state_without_server_error(api):
    client, _factory = api
    response = client.get(
        "/v1/auth/steam/callback?state=%E2%98%83", follow_redirects=False
    )
    _assert_login_failure_redirect(response, "invalid")


def test_steam_state_consumed_even_when_verification_fails(api, monkeypatch):
    from fastapi import HTTPException
    from app.services.steam import auth

    client, factory = api
    session_count_before = 0
    with factory() as db:
        session_count_before = len(db.scalars(select(Session)).all())

    async def failing_verify(params, return_to):
        raise HTTPException(502, "Steam verification unavailable")

    monkeypatch.setattr(auth, "verify", failing_verify)
    state = _begin_login(client)
    first = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    _assert_login_failure_redirect(first, "unavailable")
    # The state row was consumed before network verification: no replay.
    second = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    _assert_login_failure_redirect(second, "invalid")
    with factory() as db:
        assert len(db.scalars(select(Session)).all()) == session_count_before
