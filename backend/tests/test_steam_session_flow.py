"""End-to-end Steam OpenID + server-side session flow tests.

OpenID network calls run through httpx.MockTransport via the real auth.verify
implementation. Nothing in this module is imported by production code.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main as main_module
from app.api.security import digest
from app.core.config import settings
from app.main import app, buckets
from app.models.database import (
    Base,
    Favorite,
    LoginState,
    Notification,
    Session,
    User,
    db_session,
)
from app.services.steam import auth, profiles
from app.services.steam.auth import ENDPOINT, NS

REAL_VERIFY = auth.verify
STEAM_A = "76561198000000011"
STEAM_B = "76561198000000022"


def identity_url(steam_id):
    return f"https://steamcommunity.com/openid/id/{steam_id}"


@pytest.fixture
def api():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def _start_login(client):
    start = client.get("/v1/auth/steam", follow_redirects=False)
    assert start.status_code == 307
    assert start.headers["location"].startswith(
        "https://steamcommunity.com/openid/login?"
    )
    query = parse_qs(urlparse(start.headers["location"]).query)
    return_to = query["openid.return_to"][0]
    state = parse_qs(urlparse(return_to).query)["state"][0]
    assert client.cookies.get("cs2_login") == state
    return state, return_to


def _openid_params(state, steam_id=STEAM_A):
    expected_return_to = (
        settings.app_base_url.rstrip("/")
        + f"/v1/auth/steam/callback?{urlencode({'state': state})}"
    )
    return {
        "state": state,
        "openid.ns": NS,
        "openid.mode": "id_res",
        "openid.op_endpoint": ENDPOINT,
        "openid.return_to": expected_return_to,
        "openid.identity": identity_url(steam_id),
        "openid.claimed_id": identity_url(steam_id),
        "openid.signed": (
            "op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle"
        ),
        "openid.response_nonce": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        + "nonce",
        "openid.assoc_handle": "handle-test",
    }


def _patch_openid_transport(monkeypatch, handler, steam_profile=None):
    transport = httpx.MockTransport(handler)

    async def verify_with_transport(params, return_to):
        return await REAL_VERIFY(params, return_to, transport=transport)

    async def default_profile(steam_id):
        if steam_profile is not None:
            return steam_profile(steam_id)
        return {"personaname": f"Steam {steam_id[-4:]}", "avatarfull": ""}

    monkeypatch.setattr(main_module.auth, "verify", verify_with_transport)
    monkeypatch.setattr(profiles, "profile", default_profile)


def _valid_transport_handler(request):
    assert str(request.url) == ENDPOINT
    body = request.content.decode()
    assert "openid.mode=check_authentication" in body
    return httpx.Response(200, text=f"ns:{NS}\nis_valid:true\n")


def _callback(client, params):
    return client.get(
        "/v1/auth/steam/callback", params=params, follow_redirects=False
    )


def _login_url_reason(response):
    assert response.status_code == 307
    target = urlparse(response.headers["location"])
    assert target.netloc == urlparse(settings.mobile_url).netloc
    assert target.path == "/welcome"
    query = parse_qs(target.query)
    assert set(query) == {"auth_error"}
    assert query["auth_error"][0] in {
        "invalid",
        "expired",
        "cancelled",
        "failed",
        "unavailable",
    }
    return query["auth_error"][0]


def test_real_openid_login_creates_cookie_session_redirects_dashboard(api, monkeypatch):
    client, factory = api
    _patch_openid_transport(
        monkeypatch,
        _valid_transport_handler,
        lambda sid: {
            "personaname": "Verified Steam User",
            "avatarfull": f"https://avatars.steamstatic.test/{sid}.jpg",
        },
    )
    state, return_to = _start_login(client)
    assert return_to.endswith(f"/v1/auth/steam/callback?{urlencode({'state': state})}")
    assert client.get("/v1/me").status_code == 401
    # Steam redirects the user agent back to return_to with signed openid.* fields.
    response = _callback(client, _openid_params(state))
    assert response.status_code == 307
    target = urlparse(response.headers["location"])
    assert target.netloc == urlparse(settings.mobile_url).netloc
    assert target.path == "/"  # Authenticated users land directly on Dashboard.

    cookies = response.headers.get_list("set-cookie")
    session_header = next(
        line for line in cookies if line.startswith("cs2_session=")
    )
    assert "HttpOnly" in session_header and "Path=/" in session_header
    session_token = client.cookies.get("cs2_session")
    assert session_token and state not in session_token

    me_response = client.get("/v1/me")
    me = me_response.json()
    assert me["steamId"] == STEAM_A
    assert me["nickname"] == "Verified Steam User"
    assert me["faceitId"] is None and me["settings"] == {}
    assert len(me["csrf"]) > 20
    assert session_token not in me_response.text

    with factory() as db:
        # Only the SHA-256 hash is persisted, never the raw bearer token.
        assert db.get(Session, session_token) is None
        row = db.get(Session, digest(session_token))
        assert row is not None
        assert row.csrf == me["csrf"]
        assert db.get(LoginState, digest(state)) is None


@pytest.mark.parametrize(
    "mutation,expected_reason",
    [
        (lambda p: p.update({"openid.signed": "identity"}), "invalid"),
        (
            lambda p: p.update({"openid.return_to": "https://evil.example/steal"}),
            "invalid",
        ),
        (
            lambda p: p.update({"openid.identity": "https://evil.example/id/1"}),
            "invalid",
        ),
        (
            lambda p: p.update(
                {
                    "openid.claimed_id": "https://steamcommunity.com/openid/id/76561198000009999"
                }
            ),
            "invalid",
        ),
        (
            lambda p: p.update(
                {"openid.claimed_id": "https://steamcommunity.com/openid/id/123"}
            ),
            "invalid",
        ),
        (
            lambda p: p.update({"openid.response_nonce": "2020-01-01T00:00:00Zold"}),
            "invalid",
        ),
        (
            lambda p: p.update({"openid.ns": "https://evil.example/ns"}),
            "invalid",
        ),
    ],
)
def test_real_openid_invalid_parameters_create_no_session(
    api, monkeypatch, mutation, expected_reason
):
    client, factory = api
    transport_calls = []

    def counting_handler(request):
        transport_calls.append(request)
        return _valid_transport_handler(request)

    _patch_openid_transport(monkeypatch, counting_handler)
    state, _ = _start_login(client)
    params = _openid_params(state)
    mutation(params)
    response = _callback(client, params)
    assert _login_url_reason(response) == expected_reason
    assert state not in response.headers["location"]
    assert transport_calls == []  # Rejected locally before provider verification.
    assert client.get("/v1/me").status_code == 401
    with factory() as db:
        assert db.scalars(select(Session)).all() == []
        # State is single-use even when provider signature checks fail locally.
        assert db.get(LoginState, digest(state)) is None


def test_openid_provider_rejects_signature_consumes_state(api, monkeypatch):
    client, factory = api

    def rejecting(_request):
        return httpx.Response(200, text=f"ns:{NS}\nis_valid:false\n")

    _patch_openid_transport(monkeypatch, rejecting)
    state, _ = _start_login(client)
    response = _callback(client, _openid_params(state))
    assert _login_url_reason(response) == "failed"
    assert client.get("/v1/me").status_code == 401
    replay = _callback(client, _openid_params(state))
    assert _login_url_reason(replay) == "invalid"
    with factory() as db:
        assert db.scalars(select(Session)).all() == []


def test_openid_cancelled_and_network_failure_never_issue_session(api, monkeypatch):
    client, factory = api
    calls = []

    def fail_transport(request):
        calls.append(request)
        raise httpx.ConnectError("connection failed")

    _patch_openid_transport(monkeypatch, fail_transport)

    state_cancel, _ = _start_login(client)
    cancelled = _callback(
        client, {"state": state_cancel, "openid.mode": "cancel"}
    )
    assert _login_url_reason(cancelled) == "cancelled"
    assert calls == []  # Provider verification is never called for cancel.

    state_fail, _ = _start_login(client)
    failed = _callback(client, _openid_params(state_fail))
    assert _login_url_reason(failed) == "unavailable"
    assert len(calls) == 1
    assert client.get("/v1/me").status_code == 401
    with factory() as db:
        assert db.scalars(select(Session)).all() == []


@pytest.mark.asyncio
async def test_two_concurrent_callbacks_only_one_consumes_state(api, monkeypatch):
    client, factory = api
    started = asyncio.Event()
    release = asyncio.Event()
    transport_calls = []

    async def gated_handler(request):
        transport_calls.append(request)
        started.set()
        await asyncio.wait_for(release.wait(), timeout=5)
        return _valid_transport_handler(request)

    transport = httpx.MockTransport(gated_handler)

    async def verify_with_transport(params, return_to):
        return await REAL_VERIFY(params, return_to, transport=transport)

    monkeypatch.setattr(main_module.auth, "verify", verify_with_transport)
    state, _ = _start_login(client)
    url = "/v1/auth/steam/callback?" + urlencode(_openid_params(state))
    cookie_header = {"Cookie": f"cs2_login={state}"}

    transport_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    )
    try:
        task_one = asyncio.create_task(
            transport_client.get(url, headers=cookie_header, follow_redirects=False)
        )
        # Deterministic gate: task one consumed state and reached provider
        # verification (after commit) before task two even starts.
        await asyncio.wait_for(started.wait(), timeout=5)
        second = await transport_client.get(
            url, headers=cookie_header, follow_redirects=False
        )
        assert _login_url_reason(second) == "invalid"
        assert len(transport_calls) == 1  # Never reached Steam verify.
        release.set()
        first = await task_one
        assert first.status_code == 307
        assert urlparse(first.headers["location"]).path == "/"
    finally:
        release.set()
        await transport_client.aclose()

    with factory() as db:
        assert len(db.scalars(select(Session)).all()) == 1
        assert len(db.scalars(select(LoginState)).all()) == 0


def _add_user_session(factory, steam_id, token, csrf, faceit_id=None, **user_kwargs):
    with factory() as db:
        user = db.scalar(select(User).where(User.steam_id == steam_id))
        if user is None:
            user = User(steam_id=steam_id, nickname=f"Steam {steam_id[-2:]}", **user_kwargs)
            db.add(user)
            db.flush()
        db.add(
            Session(
                token_hash=digest(token),
                user_id=user.id,
                csrf=csrf,
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()
        return user.id


def test_expired_session_and_server_side_logout_revocation(api):
    client, factory = api
    with factory() as db:
        user = User(steam_id=STEAM_A, nickname="Owner")
        db.add(user)
        db.flush()
        db.add(
            Session(
                token_hash=digest("expired-token"),
                user_id=user.id,
                csrf="old-csrf",
                expires=datetime.now(timezone.utc) - timedelta(seconds=1),
            )
        )
        db.commit()

    client.cookies.set("cs2_session", "expired-token")
    assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/favorites").status_code == 401

    _add_user_session(factory, STEAM_A, "live-token", "live-csrf")
    # Remove the expired row's influence by rotating to the valid token.
    client.cookies.set("cs2_session", "live-token")
    assert client.get("/v1/me").status_code == 200
    out = client.post("/v1/auth/logout", headers={"x-csrf-token": "live-csrf"})
    assert out.status_code == 200
    assert _logout_cleared_cookie(out)
    with factory() as db:
        assert db.get(Session, digest("live-token")) is None
        # Expired row is still invalid too.
        assert db.get(Session, digest("expired-token")) is not None
    # Even if a stolen raw cookie is replayed, server revocation rejects it.
    client.cookies.set("cs2_session", "live-token")
    assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/catalog").status_code == 401


def _logout_cleared_cookie(response):
    return any(
        line.startswith("cs2_session=") and "Max-Age=0" in line
        for line in response.headers.get_list("set-cookie")
    )


def test_account_switch_rotates_previous_session_and_isolates_data(api, monkeypatch):
    client, factory = api
    user_a_id = _add_user_session(
        factory, STEAM_A, "user-a-token", "csrf-a", faceit_id="faceit-a"
    )
    with factory() as db:
        db.add(Favorite(user_id=user_a_id, item_id="ak47-redline"))
        a = db.get(User, user_a_id)
        a.settings = {"sound": False, "theme": "light"}
        db.add(
            Notification(
                user_id=user_a_id,
                event_id="match_status_finished:m-a",
                title="A private notification",
            )
        )
        db.commit()

    _patch_openid_transport(
        monkeypatch,
        _valid_transport_handler,
        lambda sid: {"personaname": f"Real Steam {sid[-4:]}", "avatarfull": ""},
    )

    client.cookies.set("cs2_session", "user-a-token")
    assert client.get("/v1/me").json()["steamId"] == STEAM_A
    assert client.get("/v1/favorites").json() == ["ak47-redline"]

    state, _ = _start_login(client)
    switched = _callback(client, _openid_params(state, steam_id=STEAM_B))
    assert switched.status_code == 307
    assert urlparse(switched.headers["location"]).path == "/"

    # The previous session record was deleted server-side, not just overwritten.
    with factory() as db:
        assert db.get(Session, digest("user-a-token")) is None

    b_me = client.get("/v1/me").json()
    assert b_me["steamId"] == STEAM_B
    assert b_me["faceitId"] is None  # Never inherits A's linked FACEIT account.
    assert b_me["settings"] != {"sound": False, "theme": "light"}
    assert b_me["csrf"] != "csrf-a"
    assert client.get("/v1/favorites").json() == []
    assert client.get("/v1/notifications").json() == []
    assert client.get("/v1/snapshots").json() == []

    # Account A's revoked session token is dead server-side even if replayed;
    # A's account data was not deleted (re-auth for A would fetch its own row).
    replay_a = client.get(
        "/v1/me", headers={"Cookie": "cs2_session=user-a-token"}
    )
    assert replay_a.status_code == 401
    with factory() as db:
        assert db.scalar(select(User).where(User.steam_id == STEAM_A)) is not None


def test_missing_faceit_returns_honest_contract_without_provider_calls(api, monkeypatch):
    from app.services.faceit import matches, players, statistics

    client, factory = api
    _add_user_session(factory, STEAM_A, "steam-only-token", "csrf-steam")

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("FACEIT provider must not be called when unlinked")

    monkeypatch.setattr(players, "player", forbidden)
    monkeypatch.setattr(statistics, "statistics", forbidden)
    monkeypatch.setattr(matches, "history", forbidden)
    monkeypatch.setattr(matches, "history_maps", forbidden)
    monkeypatch.setattr(matches, "detail_bundle", forbidden)

    client.cookies.set("cs2_session", "steam-only-token")
    assert client.get("/v1/snapshots").status_code == 200
    assert client.get("/v1/snapshots").json() == []
    for path in ("/v1/stats", "/v1/matches", "/v1/matches/m-123"):
        response = client.get(path)
        assert response.status_code == 409
        assert response.json()["detail"] == "Connect FACEIT in Profile"


def test_user_owned_records_are_isolated_between_sessions(api):
    _, factory = api
    a_id = _add_user_session(factory, STEAM_A, "token-a", "csrf-a")
    b_id = _add_user_session(factory, STEAM_B, "token-b", "csrf-b")
    with factory() as db:
        db.add(Favorite(user_id=a_id, item_id="ak47-redline"))
        db.add(Favorite(user_id=b_id, item_id="awp-asiimov"))
        db.add(
            Notification(
                user_id=a_id,
                event_id="match_status_started:only-a",
                title="Only A notification",
            )
        )
        db.commit()
        a_note = db.scalar(select(Notification).where(Notification.user_id == a_id))

    def request_for(token):
        client = TestClient(app)
        client.cookies.set("cs2_session", token)
        return client

    with request_for("token-a") as client_a, request_for("token-b") as client_b:
        assert client_a.get("/v1/favorites").json() == ["ak47-redline"]
        assert client_b.get("/v1/favorites").json() == ["awp-asiimov"]
        assert [n["title"] for n in client_b.get("/v1/notifications").json()] == []
        assert (
            client_b.post(
                f"/v1/notifications/{a_note.id}/read",
                headers={"x-csrf-token": "csrf-b"},
            ).status_code
            == 404
        )
        assert client_a.get("/v1/notifications").json()[0]["read"] is False


def test_explicit_add_switch_and_logout(api, monkeypatch):
    client, factory = api
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _callback(client, _openid_params(_start_login(client)[0]))
    path = "/v1/accounts/steam"
    first = client.cookies["cs2_session"]
    headers = {"x-csrf-token": client.get("/v1/me").json()["csrf"]}
    with factory() as db:
        expires = db.get(Session, digest(first)).expires
    assert client.post(path + "/add").status_code == 403
    switch = f"{path}/{STEAM_A}/switch"
    assert client.post(f"{path}/{STEAM_B}/switch", headers=headers).status_code == 404
    for _ in range(2):
        result = client.post(path + "/add", headers=headers)
        assert result.json()["url"].startswith(ENDPOINT)
        state = client.cookies["cs2_login"]
        assert _callback(client, _openid_params(state, STEAM_B)).status_code == 307
        profile = client.get("/v1/me").json()
        assert profile["steamId"] == STEAM_B
        headers = {"x-csrf-token": profile["csrf"]}
    listed = client.get(path).json()
    assert [a["steamId"] for a in listed["accounts"]] == [STEAM_A, STEAM_B]
    assert listed["maxAccounts"] == 5
    assert client.post(switch).status_code == 403
    assert client.post(switch, headers=headers).status_code == 200
    assert client.post(switch, headers=headers).status_code == 403
    profile = client.get("/v1/me").json()
    assert profile["steamId"] == STEAM_A
    with factory() as db:
        assert db.get(Session, digest(first)) is None
        assert db.get(Session, digest(client.cookies["cs2_session"])).expires == expires
    headers = {"x-csrf-token": profile["csrf"]}
    client.post(path + "/add", headers=headers)
    state = client.cookies["cs2_login"]
    assert client.post("/v1/auth/logout", headers=headers).status_code == 200
    assert _login_url_reason(_callback(client, _openid_params(state, STEAM_B))) == "expired"
    assert client.get(path).status_code == 401


# --- Phase 02: account limit, removal, replay and cross-session races ------

STEAM_C = "76561198000000033"
ACCOUNTS_PATH = "/v1/accounts/steam"


def _login(client, steam_id=STEAM_A):
    return _callback(client, _openid_params(_start_login(client)[0], steam_id))


def _begin_add(client):
    profile = client.get("/v1/me").json()
    headers = {"x-csrf-token": profile["csrf"]}
    result = client.post(ACCOUNTS_PATH + "/add", headers=headers)
    assert result.status_code == 200, result.text
    return client.cookies["cs2_login"]


def _add_account(client, steam_id):
    return _callback(client, _openid_params(_begin_add(client), steam_id))


def _csrf(client):
    return {"x-csrf-token": client.get("/v1/me").json()["csrf"]}


def _account_ids(client):
    return [row["steamId"] for row in client.get(ACCOUNTS_PATH).json()["accounts"]]


def test_account_limit_refuses_new_identity_but_keeps_existing_session(
    api, monkeypatch
):
    client, factory = api
    monkeypatch.setattr(settings, "steam_accounts_max_per_session", 2)
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    assert _add_account(client, STEAM_B).status_code == 307
    assert client.get("/v1/me").json()["steamId"] == STEAM_B
    token_before = client.cookies["cs2_session"]
    with factory() as db:
        expires_before = db.get(Session, digest(token_before)).expires

    # The reported bound follows configuration, never a client constant.
    assert client.get(ACCOUNTS_PATH).json()["maxAccounts"] == 2
    refused = _add_account(client, STEAM_C)
    assert refused.status_code == 307
    target = urlparse(refused.headers["location"])
    assert target.path == "/profile"
    assert parse_qs(target.query)["account"] == ["limit"]
    # Nothing about the live session changed: same cookie, same account,
    # same collection, same expiry, and the presented CSRF still works.
    assert client.cookies["cs2_session"] == token_before
    assert client.get("/v1/me").json()["steamId"] == STEAM_B
    assert _account_ids(client) == [STEAM_A, STEAM_B]
    with factory() as db:
        assert db.get(Session, digest(token_before)).expires == expires_before

    # Re-verifying a remembered identity at the limit is a switch, allowed.
    existing = _add_account(client, STEAM_A)
    target = urlparse(existing.headers["location"])
    assert parse_qs(target.query)["account"] == ["existing"]
    assert client.get("/v1/me").json()["steamId"] == STEAM_A
    assert _account_ids(client) == [STEAM_A, STEAM_B]


def test_remove_inactive_account_rotates_and_preserves_expiry(api, monkeypatch):
    client, factory = api
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    _add_account(client, STEAM_B)  # B active, A remembered
    token_before = client.cookies["cs2_session"]
    csrf_before = _csrf(client)
    with factory() as db:
        expires = db.get(Session, digest(token_before)).expires

    assert client.delete(f"{ACCOUNTS_PATH}/{STEAM_A}").status_code == 403
    unknown = client.delete(
        f"{ACCOUNTS_PATH}/76561198000000999", headers=csrf_before
    )
    assert unknown.status_code == 404

    removed = client.delete(f"{ACCOUNTS_PATH}/{STEAM_A}", headers=csrf_before)
    assert removed.status_code == 200
    assert removed.json() == {"ok": True, "loggedOut": False, "activeSteamId": STEAM_B}
    # Rotation: new bearer + CSRF, original expiry preserved.
    assert client.cookies["cs2_session"] != token_before
    with factory() as db:
        assert db.get(Session, digest(token_before)) is None
        assert (
            db.get(Session, digest(client.cookies["cs2_session"])).expires == expires
        )
    assert _account_ids(client) == [STEAM_B]
    assert client.get("/v1/me").json()["steamId"] == STEAM_B
    # The removed identity and the pre-rotation CSRF are both dead.
    assert (
        client.post(f"{ACCOUNTS_PATH}/{STEAM_A}/switch", headers=csrf_before).status_code
        == 403
    )
    assert (
        client.post(
            f"{ACCOUNTS_PATH}/{STEAM_A}/switch", headers=_csrf(client)
        ).status_code
        == 404
    )
    assert (
        client.delete(f"{ACCOUNTS_PATH}/{STEAM_A}", headers=_csrf(client)).status_code
        == 404
    )


def test_remove_active_account_switches_then_last_removal_logs_out(
    api, monkeypatch
):
    client, factory = api
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    _add_account(client, STEAM_B)  # B active

    removed = client.delete(f"{ACCOUNTS_PATH}/{STEAM_B}", headers=_csrf(client))
    assert removed.json() == {"ok": True, "loggedOut": False, "activeSteamId": STEAM_A}
    assert client.get("/v1/me").json()["steamId"] == STEAM_A
    assert _account_ids(client) == [STEAM_A]

    token_before = client.cookies["cs2_session"]
    removed_last = client.delete(f"{ACCOUNTS_PATH}/{STEAM_A}", headers=_csrf(client))
    assert removed_last.json() == {"ok": True, "loggedOut": True}
    with factory() as db:
        assert db.get(Session, digest(token_before)) is None
    assert client.get("/v1/me").status_code == 401
    assert client.get(ACCOUNTS_PATH).status_code == 401


def test_add_callback_replay_and_stale_session_are_rejected(api, monkeypatch):
    client, factory = api
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    token_a = client.cookies["cs2_session"]
    csrf_a = _csrf(client)

    state = _begin_add(client)
    params = _openid_params(state, STEAM_B)
    assert _callback(client, params).status_code == 307
    assert client.get("/v1/me").json()["steamId"] == STEAM_B
    token_b = client.cookies["cs2_session"]
    assert token_b != token_a

    # Replaying the consumed add callback creates nothing and rotates nothing.
    assert _login_url_reason(_callback(client, params)) == "invalid"
    assert client.cookies["cs2_session"] == token_b
    assert _account_ids(client) == [STEAM_A, STEAM_B]

    # A tab still holding the superseded cookie/CSRF pair is unauthenticated.
    with TestClient(app) as stale:
        stale.cookies.set("cs2_session", token_a)
        assert stale.get("/v1/me").status_code == 401
        assert stale.get(ACCOUNTS_PATH).status_code == 401
        assert (
            stale.post(f"{ACCOUNTS_PATH}/{STEAM_A}/switch", headers=csrf_a).status_code
            == 401
        )
        assert stale.delete(f"{ACCOUNTS_PATH}/{STEAM_A}", headers=csrf_a).status_code == 401


@pytest.fixture
def api_file(tmp_path):
    """File-backed SQLite so concurrent TestClients use distinct connections."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'accounts.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def test_concurrent_switch_consumes_session_exactly_once(api_file, monkeypatch):
    import threading

    client, factory = api_file
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    _add_account(client, STEAM_B)
    token = client.cookies["cs2_session"]
    headers = _csrf(client)
    barrier = threading.Barrier(2)
    outcomes = []

    def worker():
        with TestClient(app) as thread_client:
            thread_client.cookies.set("cs2_session", token)
            barrier.wait(timeout=10)
            response = thread_client.post(
                f"{ACCOUNTS_PATH}/{STEAM_A}/switch", headers=headers
            )
            outcomes.append(response.status_code)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert outcomes.count(200) == 1, outcomes
    assert all(code in {200, 401, 403, 409} for code in outcomes), outcomes
    with factory() as db:
        assert db.get(Session, digest(token)) is None


def test_add_callback_after_previous_session_expiry_fails_expired(api, monkeypatch):
    client, factory = api
    _patch_openid_transport(monkeypatch, _valid_transport_handler)
    _login(client)
    state = _begin_add(client)
    with factory() as db:
        row = db.get(Session, digest(client.cookies["cs2_session"]))
        row.expires = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    response = _callback(client, _openid_params(state, STEAM_B))
    assert _login_url_reason(response) == "expired"
    assert client.get("/v1/me").status_code == 401
