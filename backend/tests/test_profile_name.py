"""Real Steam persona-name behaviour (no fabricated placeholders).

Covers:
- the Steam adapter never invents a name when the key is missing, the lookup
  fails, or the payload contains no valid persona name;
- long, Unicode and special-character persona names survive the full path
  (Steam payload → stored user → /v1/me → refresh endpoint);
- the callback stores the real name, keeps the last valid name on failure,
  and a brand-new account with a failing lookup reports profileAvailable=false
  instead of a placeholder;
- POST /v1/me/profile/refresh reflects a Steam name change, keeps the last
  valid name on a Steam failure (502), enforces authentication and CSRF;
- logout revokes the session so the previous account's identity is no longer
  readable through /v1/me.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import main as main_module
from app.api.security import digest
from app.main import app, buckets
from app.models.database import Base, Session, User, db_session
from app.services.steam import profiles


def _make_client(tmp_path, nickname="Test"):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'profile.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        user = User(steam_id="76561198000000000", nickname=nickname)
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
    return engine, factory, override


@pytest.fixture
def api(tmp_path):
    engine, factory, _override = _make_client(tmp_path)
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def _begin_login(client):
    start = client.get("/v1/auth/steam", follow_redirects=False)
    query = parse_qs(urlparse(start.headers["location"]).query)
    return parse_qs(urlparse(query["openid.return_to"][0]).query)["state"][0]


def _mock_openid(monkeypatch, steam_id="76561198000000000"):
    from app.services.steam import auth

    async def verify(params, return_to):
        return steam_id

    monkeypatch.setattr(auth, "verify", verify)


# --- Steam adapter: never fabricate a name ---------------------------------


@pytest.mark.asyncio
async def test_profile_without_api_key_fails_instead_of_placeholder(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "")
    with pytest.raises(profiles.ProfileUnavailable):
        await profiles.profile("76561198000000000")


@pytest.mark.asyncio
async def test_profile_empty_players_fails_instead_of_private_placeholder(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")

    def handler(request):
        return httpx.Response(200, json={"response": {"players": []}})

    with pytest.raises(profiles.ProfileUnavailable):
        await profiles.profile("76561198000000000", httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_profile_missing_or_blank_personaname_fails(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")

    for player in (
        {"steamid": "76561198000000000", "avatarfull": "https://x.test/a"},
        {"steamid": "76561198000000000", "personaname": "   ", "avatarfull": ""},
        {"steamid": "76561198000000000", "personaname": None, "avatarfull": ""},
    ):
        def handler(request, player=player):
            return httpx.Response(200, json={"response": {"players": [player]}})

        with pytest.raises(profiles.ProfileUnavailable):
            await profiles.profile("76561198000000000", httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_profile_ignores_another_steamid_in_payload(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")

    def handler(request):
        return httpx.Response(
            200,
            json={
                "response": {
                    "players": [
                        {"steamid": "76561198000000009", "personaname": "Someone Else"}
                    ]
                }
            },
        )

    with pytest.raises(profiles.ProfileUnavailable):
        await profiles.profile("76561198000000000", httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_profile_preserves_long_unicode_and_special_names(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")
    names = [
        "علی رضایی | CS2",
        "玩家名字 🎯",
        "xX_Dr4g0n-Sl4y3r_Xx [VIP] ★★",
        "Ω≈ç√∫˜µ≤≥÷",
        "A" * 255,
    ]

    for name in names:
        def handler(request, name=name):
            return httpx.Response(
                200,
                json={
                    "response": {
                        "players": [
                            {
                                "steamid": "76561198000000000",
                                "personaname": name,
                                "avatarfull": "https://avatars.test/a.jpg",
                            }
                        ]
                    }
                },
            )

        result = await profiles.profile(
            "76561198000000000", httpx.MockTransport(handler)
        )
        assert result["personaname"] == name
        assert result["avatarfull"] == "https://avatars.test/a.jpg"


@pytest.mark.asyncio
async def test_overlong_name_is_bounded_and_non_http_avatar_dropped(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")

    def handler(request):
        return httpx.Response(
            200,
            json={
                "response": {
                    "players": [
                        {
                            "steamid": "76561198000000000",
                            "personaname": "B" * 400,
                            "avatarfull": "javascript:alert(1)",
                        }
                    ]
                }
            },
        )

    result = await profiles.profile("76561198000000000", httpx.MockTransport(handler))
    assert result["personaname"] == "B" * 255
    assert result["avatarfull"] == ""


# --- Login callback --------------------------------------------------------


def test_callback_stores_real_unicode_name(api, monkeypatch):
    client, _factory = api
    _mock_openid(monkeypatch)
    calls = []

    async def profile(steam_id):
        calls.append(steam_id)
        return {
            "personaname": "玩家名字 🎯",
            "avatarfull": "https://avatars.test/a.jpg",
        }

    monkeypatch.setattr(profiles, "profile", profile)
    state = _begin_login(client)
    response = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    assert response.status_code == 307
    assert calls == ["76561198000000000"]
    body = client.get("/v1/me").json()
    assert body["nickname"] == "玩家名字 🎯"
    assert body["avatar"] == "https://avatars.test/a.jpg"
    assert body["profileAvailable"] is True
    assert body["profileSyncedAt"]


def test_new_account_with_failed_lookup_has_no_placeholder_name(api, monkeypatch):
    client, _factory = api
    _mock_openid(monkeypatch, steam_id="76561198000000001")

    async def profile(steam_id):
        raise profiles.ProfileUnavailable("Steam profile unavailable")

    monkeypatch.setattr(profiles, "profile", profile)
    state = _begin_login(client)
    response = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    assert response.status_code == 307
    body = client.get("/v1/me").json()
    assert body["steamId"] == "76561198000000001"
    assert body["nickname"] == ""
    assert body["profileAvailable"] is False
    assert body["profileSyncedAt"] is None


def test_repeated_login_with_failing_lookup_keeps_last_valid_name(api, monkeypatch):
    client, factory = api
    with factory() as db:
        user = db.query(User).filter_by(steam_id="76561198000000000").one()
        user.nickname = "Last Known Name"
        user.avatar = "https://avatars.test/old.jpg"
        db.commit()
    _mock_openid(monkeypatch)

    async def profile(steam_id):
        raise profiles.ProfileUnavailable("Steam profile unavailable")

    monkeypatch.setattr(profiles, "profile", profile)
    state = _begin_login(client)
    assert (
        client.get(
            f"/v1/auth/steam/callback?state={state}", follow_redirects=False
        ).status_code
        == 307
    )
    # The new session belongs to the same account; its last valid name stays.
    client.cookies.set("cs2_session", client.cookies.get("cs2_session"))
    body = client.get("/v1/me").json()
    assert body["nickname"] == "Last Known Name"
    assert body["avatar"] == "https://avatars.test/old.jpg"
    assert body["profileAvailable"] is True


# --- /v1/me and refresh endpoint ------------------------------------------


def test_me_reports_profile_state_for_seeded_user(api):
    client, _factory = api
    client.cookies.set("cs2_session", "token")
    body = client.get("/v1/me").json()
    assert body["nickname"] == "Test"
    assert body["profileAvailable"] is True
    assert body["profileSyncedAt"] is None


def test_me_reports_unavailable_for_legacy_placeholder(api):
    client, factory = api
    with factory() as db:
        user = db.query(User).filter_by(steam_id="76561198000000000").one()
        user.nickname = ""
        db.commit()
    client.cookies.set("cs2_session", "token")
    body = client.get("/v1/me").json()
    assert body["nickname"] == ""
    assert body["profileAvailable"] is False


def test_refresh_updates_name_after_steam_name_change(api, monkeypatch):
    client, factory = api
    client.cookies.set("cs2_session", "token")
    current = {"name": "Old Name"}

    async def profile(steam_id):
        assert steam_id == "76561198000000000"
        return {"personaname": current["name"], "avatarfull": "https://a.test/new.jpg"}

    monkeypatch.setattr(profiles, "profile", profile)
    changed = client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
    )
    assert changed.status_code == 200
    assert changed.json()["nickname"] == "Old Name"
    assert changed.json()["profileAvailable"] is True

    current["name"] = "New Name ✨"
    updated = client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
    )
    assert updated.status_code == 200
    assert updated.json()["nickname"] == "New Name ✨"
    assert updated.json()["avatar"] == "https://a.test/new.jpg"
    assert updated.json()["profileSyncedAt"]
    # The change is persisted, so a later /v1/me (e.g. after refresh) agrees.
    assert client.get("/v1/me").json()["nickname"] == "New Name ✨"
    with factory() as db:
        user = db.query(User).filter_by(steam_id="76561198000000000").one()
        assert user.nickname == "New Name ✨"


def test_refresh_failure_keeps_last_valid_name_and_returns_502(api, monkeypatch):
    client, _factory = api
    client.cookies.set("cs2_session", "token")

    async def profile(steam_id):
        raise profiles.ProfileUnavailable("Steam profile unavailable")

    monkeypatch.setattr(profiles, "profile", profile)
    response = client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "Steam profile unavailable; try again"
    # Previously valid name and avatar are untouched.
    body = client.get("/v1/me").json()
    assert body["nickname"] == "Test"
    assert body["profileAvailable"] is True


def test_refresh_rejects_blank_personaname_without_clobbering(api, monkeypatch):
    client, _factory = api
    client.cookies.set("cs2_session", "token")

    async def profile(steam_id):
        return {"personaname": "   ", "avatarfull": "https://a.test/x.jpg"}

    monkeypatch.setattr(profiles, "profile", profile)
    response = client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
    )
    assert response.status_code == 502
    assert client.get("/v1/me").json()["nickname"] == "Test"


def test_refresh_requires_session_and_csrf(api, monkeypatch):
    client, _factory = api

    async def profile(steam_id):
        return {"personaname": "Should Not Apply", "avatarfull": ""}

    monkeypatch.setattr(profiles, "profile", profile)
    assert client.post("/v1/me/profile/refresh").status_code == 401
    client.cookies.set("cs2_session", "token")
    assert client.post("/v1/me/profile/refresh").status_code == 403
    assert client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "wrong"}
    ).status_code == 403
    assert client.get("/v1/me").json()["nickname"] == "Test"


def test_refresh_reports_unavailable_when_no_name_can_be_obtained(api, monkeypatch):
    client, factory = api
    with factory() as db:
        user = db.query(User).filter_by(steam_id="76561198000000000").one()
        user.nickname = ""
        db.commit()
    client.cookies.set("cs2_session", "token")

    async def profile(steam_id):
        raise profiles.ProfileUnavailable("Steam profile unavailable")

    monkeypatch.setattr(profiles, "profile", profile)
    failed = client.post("/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"})
    assert failed.status_code == 502
    body = client.get("/v1/me").json()
    assert body["nickname"] == ""
    assert body["profileAvailable"] is False

    async def working_profile(steam_id):
        return {"personaname": "Recovered Name", "avatarfull": ""}

    monkeypatch.setattr(profiles, "profile", working_profile)
    recovered = client.post(
        "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
    )
    assert recovered.status_code == 200
    assert recovered.json()["nickname"] == "Recovered Name"
    assert recovered.json()["profileAvailable"] is True


@pytest.mark.asyncio
async def test_refresh_does_not_leak_steam_api_key_on_failure(api, monkeypatch, caplog):
    import logging

    client, _factory = api
    client.cookies.set("cs2_session", "token")
    secret = "steam-secret-key-profile-refresh"
    monkeypatch.setattr(profiles.settings, "steam_api_key", secret)

    # The real adapter is exercised with a failing upstream transport.
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(profiles.ProfileUnavailable) as error:
            await profiles.profile(
                "76561198000000000",
                httpx.MockTransport(lambda request: httpx.Response(500, json={})),
            )
    assert secret not in str(error.value)
    assert secret not in caplog.text

    # And the endpoint surfaces only a generic 502 detail.
    failed = client.post("/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"})
    assert failed.status_code == 502
    assert secret not in failed.text


# --- Logout clears the previous account identity --------------------------


def test_logout_clears_previous_account_identity(api, monkeypatch):
    client, factory = api
    client.cookies.set("cs2_session", "token")

    async def profile(steam_id):
        return {"personaname": "Account One", "avatarfull": "https://a.test/1.jpg"}

    monkeypatch.setattr(profiles, "profile", profile)
    assert (
        client.post(
            "/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}
        ).json()["nickname"]
        == "Account One"
    )
    assert client.post("/v1/auth/logout", headers={"x-csrf-token": "csrf"}).status_code == 200
    # The revoked session token must no longer expose the old identity.
    client.cookies.set("cs2_session", "token")
    assert client.get("/v1/me").status_code == 401
    assert client.post("/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"}).status_code == 401


# --- Migration 0003 -------------------------------------------------------


def _alembic(url, *args):
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=backend,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, " | ".join((result.stdout + result.stderr).splitlines()[-3:])


def test_migration_0003_clears_placeholders_and_keeps_real_names(tmp_path):
    import sqlite3

    db_path = tmp_path / "profile_migration.db"
    url = f"sqlite:///{db_path}"
    _alembic(url, "upgrade", "0002")
    conn = sqlite3.connect(db_path)
    long_name = "L" * 120
    rows = [
        (1, "76561198000000000", "Player"),
        (2, "76561198000000001", "Steam player"),
        (3, "76561198000000002", "Private player"),
        (4, "76561198000000003", "Real 玩家 🎯"),
        (5, "76561198000000004", long_name),
    ]
    for user_id, steam_id, nickname in rows:
        conn.execute(
            "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
            " VALUES (?, ?, ?, '', NULL, '{}', '2026-01-01 00:00:00')",
            (user_id, steam_id, nickname),
        )
    conn.commit()
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    stored = dict(conn.execute("SELECT id, nickname FROM users").fetchall())
    # Fabricated placeholders are cleared; real names (Unicode, 120 chars) survive.
    assert stored[1] == "" and stored[2] == "" and stored[3] == ""
    assert stored[4] == "Real 玩家 🎯"
    assert stored[5] == long_name
    assert "profile_synced_at" in [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    # The widened column accepts a long persona name.
    conn.execute("UPDATE users SET nickname = ? WHERE id = 5", ("M" * 255,))
    conn.commit()
    assert conn.execute("SELECT nickname FROM users WHERE id = 5").fetchone()[0] == "M" * 255
    conn.close()

    # Downgrade truncates to the 0001 column width and drops sync metadata.
    _alembic(url, "downgrade", "0002")
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT nickname FROM users WHERE id = 5").fetchone()[0] == "M" * 120
    assert "profile_synced_at" not in [r[1] for r in conn.execute("PRAGMA table_info(users)")]
    conn.close()
