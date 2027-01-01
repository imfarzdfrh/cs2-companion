"""Real Steam persona-name behaviour (no fabricated placeholders).

Covers:
- the Steam adapter never invents a name when the key is missing, the lookup
  fails, or the payload contains no valid persona name;
- long, Unicode and special-character persona names survive the full path
  (Steam payload → stored user → /v1/me → refresh endpoint);
- the callback stores the real name, keeps the last valid name on failure,
  and a brand-new account with a failing lookup reports profileAvailable=false
  instead of a placeholder;
- migration 0003 clears fabricated placeholders (empty avatar) without
  touching a real Steam persona name that equals a placeholder string;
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


async def test_http_avatar_is_dropped_https_kept(monkeypatch):
    """Phase 02 review: stored avatars render on secure pages, so only
    https avatar URLs are retained; http would be mixed content."""
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")

    def handler_for(avatar):
        def handler(request):
            return httpx.Response(
                200,
                json={"response": {"players": [
                    {"steamid": "76561198000000000", "personaname": "P", "avatarfull": avatar}
                ]}},
            )
        return handler

    for avatar, expected in [
        ("http://avatars.test/a.jpg", ""),
        ("https://avatars.test/a.jpg", "https://avatars.test/a.jpg"),
        ("//avatars.test/a.jpg", ""),
        ("https://", "https://"),
    ]:
        result = await profiles.profile(
            "76561198000000000", httpx.MockTransport(handler_for(avatar))
        )
        assert result["avatarfull"] == expected, avatar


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
    # (id, steam_id, nickname, avatar). A fabricated placeholder was always
    # stored with an EMPTY avatar; a real Steam name equal to a placeholder
    # string was stored together with the avatarfull URL by the same lookup.
    rows = [
        (1, "76561198000000000", "Player", ""),
        (2, "76561198000000001", "Steam player", ""),
        (3, "76561198000000002", "Private player", ""),
        (4, "76561198000000003", "Real 玩家 🎯", "https://avatars.test/4.jpg"),
        (5, "76561198000000004", long_name, ""),
        # Real Steam users whose actual persona name equals a placeholder:
        (6, "76561198000000005", "Player", "https://avatars.test/6.jpg"),
        (7, "76561198000000006", "Steam player", "https://avatars.test/7.jpg"),
        (8, "76561198000000007", "Private player", "https://avatars.test/8.jpg"),
    ]
    for user_id, steam_id, nickname, avatar in rows:
        conn.execute(
            "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id, settings, created_at)"
            " VALUES (?, ?, ?, ?, NULL, '{}', '2026-01-01 00:00:00')",
            (user_id, steam_id, nickname, avatar),
        )
    conn.commit()
    conn.close()

    _alembic(url, "upgrade", "head")
    conn = sqlite3.connect(db_path)
    stored = dict(conn.execute("SELECT id, nickname FROM users").fetchall())
    # Fabricated placeholders (empty avatar) are cleared.
    assert stored[1] == "" and stored[2] == "" and stored[3] == ""
    # Real names survive, including 120 chars/Unicode.
    assert stored[4] == "Real 玩家 🎯"
    assert stored[5] == long_name
    # A REAL Steam name that equals a placeholder string is NOT deleted.
    assert stored[6] == "Player"
    assert stored[7] == "Steam player"
    assert stored[8] == "Private player"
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


def test_migration_0003_postgres_clears_placeholders_and_keeps_real_names():
    """Same 0003 verification on real PostgreSQL with legacy rows present.

    Runs when SEEDED_PG_DATABASE_URL is set (CI provides it). The URL is only
    an admin endpoint: the test creates a uniquely named throwaway database,
    verifies every destructive step targets exactly that database, and drops
    it in ``finally``.
    """
    import os
    import uuid

    import pytest
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    pg_url = os.environ.get("SEEDED_PG_DATABASE_URL")
    if not pg_url:
        pytest.skip("SEEDED_PG_DATABASE_URL not set")

    dbname = f"cs2prof_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        make_url(pg_url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    created = False
    try:
        with admin.begin() as conn:
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
            created = True
            owner = conn.execute(
                text("SELECT datname FROM pg_database WHERE datname = :n"), {"n": dbname}
            ).scalar()
        assert owner == dbname
    except Exception:
        if created:
            with admin.begin() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        admin.dispose()
        pytest.skip("cannot create an ephemeral PostgreSQL database")

    url = make_url(pg_url).set(database=dbname).render_as_string(hide_password=False)
    assert make_url(url).database == dbname
    engine = create_engine(url)
    try:
        def assert_current_db():
            with engine.connect() as conn:
                assert conn.execute(text("SELECT current_database()")).scalar() == dbname

        assert_current_db()
        _alembic(url, "upgrade", "0002")
        assert_current_db()

        # (id, steam_id, nickname, avatar). Fabricated placeholders carry an
        # EMPTY avatar; a real Steam persona name was stored with avatarfull.
        legacy_rows = [
            (1, "76561198000000000", "Player", ""),
            (2, "76561198000000001", "Steam player", ""),
            (3, "76561198000000002", "Private player", ""),
            (4, "76561198000000003", "Real 玩家 🎯", "https://avatars.test/4.jpg"),
            (5, "76561198000000004", "L" * 120, ""),
            # A real account whose persona name merely contains a placeholder
            # substring must be preserved verbatim.
            (6, "76561198000000005", "Player One [IRL]", ""),
            # Real Steam users whose actual persona name equals a placeholder
            # string: their successful lookup stored an avatar, so the name
            # must survive the migration untouched.
            (7, "76561198000000006", "Player", "https://avatars.test/7.jpg"),
            (8, "76561198000000007", "Steam player", "https://avatars.test/8.jpg"),
            (9, "76561198000000008", "Private player", "https://avatars.test/9.jpg"),
        ]
        with engine.begin() as conn:
            for user_id, steam_id, nickname, avatar in legacy_rows:
                conn.execute(
                    text(
                        "INSERT INTO users(id, steam_id, nickname, avatar, faceit_id,"
                        " settings, created_at) VALUES (:id, :sid, :nick, :avatar, NULL,"
                        " '{}', '2026-01-01 00:00:00')"
                    ),
                    {"id": user_id, "sid": steam_id, "nick": nickname, "avatar": avatar},
                )

        assert_current_db()
        _alembic(url, "upgrade", "head")
        assert_current_db()

        with engine.connect() as conn:
            stored = dict(conn.execute(text("SELECT id, nickname FROM users")).fetchall())
            cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_name = 'users'"
                    )
                )
            }
        # Only fabricated placeholders (empty avatar) are cleared.
        assert stored[1] == "" and stored[2] == "" and stored[3] == ""
        # Real names survive untouched, including Unicode/emoji and a name
        # that merely contains a placeholder word.
        assert stored[4] == "Real 玩家 🎯"
        assert stored[5] == "L" * 120
        assert stored[6] == "Player One [IRL]"
        # Real Steam users whose persona name equals a placeholder keep it.
        assert stored[7] == "Player"
        assert stored[8] == "Steam player"
        assert stored[9] == "Private player"
        assert "profile_synced_at" in cols

        # The widened column accepts a 255-character persona name on PostgreSQL.
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE users SET nickname = :n WHERE id = 5"), {"n": "M" * 255}
            )
            assert (
                conn.execute(text("SELECT nickname FROM users WHERE id = 5")).scalar()
                == "M" * 255
            )

        # Downgrade truncates to the 0001 width and drops sync metadata.
        assert_current_db()
        _alembic(url, "downgrade", "0002")
        assert_current_db()
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT nickname FROM users WHERE id = 5")).scalar()
                == "M" * 120
            )
            cols = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_name = 'users'"
                    )
                )
            }
            assert "profile_synced_at" not in cols
            # Real names stay intact across downgrade/upgrade.
            assert (
                conn.execute(text("SELECT nickname FROM users WHERE id = 4")).scalar()
                == "Real 玩家 🎯"
            )
        _alembic(url, "upgrade", "head")
        assert_current_db()
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT nickname FROM users WHERE id = 6")).scalar()
                == "Player One [IRL]"
            )
    finally:
        engine.dispose()
        with admin.begin() as conn:
            try:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
            except Exception:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        admin.dispose()


@pytest.mark.asyncio
async def test_profile_adapter_rejects_malformed_steam_id_without_a_request(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", "key")
    calls = []

    def handler(request):
        calls.append(request)

    for bad in ("", "abc", "7656119800000000", "765611980000000000", None, "76 61"):
        with pytest.raises(profiles.ProfileUnavailable):
            await profiles.profile(bad, httpx.MockTransport(handler))
    assert calls == []


def test_refresh_does_not_persist_when_session_revoked_during_steam_call(api, monkeypatch):
    client, factory = api
    client.cookies.set("cs2_session", "token")

    async def profile(steam_id):
        # Simulate the user signing out while the Steam request is in flight.
        with factory() as db:
            db.query(Session).delete()
            db.commit()
        return {"personaname": "Late Response", "avatarfull": "https://a.test/late.jpg"}

    monkeypatch.setattr(profiles, "profile", profile)
    response = client.post("/v1/me/profile/refresh", headers={"x-csrf-token": "csrf"})
    assert response.status_code == 401
    # Neither the response nor the stored row carries the late profile data.
    assert "Late Response" not in response.text
    with factory() as db:
        user = db.query(User).filter_by(steam_id="76561198000000000").one()
        assert user.nickname == "Test"
        assert user.profile_synced_at is None


@pytest.mark.asyncio
async def test_overlapping_profile_fetches_share_one_steam_call(monkeypatch):
    import asyncio

    calls = []
    gate = asyncio.Event()

    async def profile(steam_id):
        calls.append(steam_id)
        await gate.wait()
        return {"personaname": "Coalesced", "avatarfull": ""}

    monkeypatch.setattr(profiles, "profile", profile)
    first = asyncio.create_task(main_module._fetch_steam_profile("76561198000000000"))
    await asyncio.sleep(0)
    second = asyncio.create_task(main_module._fetch_steam_profile("76561198000000000"))
    await asyncio.sleep(0)
    third = asyncio.create_task(main_module._fetch_steam_profile("76561198000000001"))
    await asyncio.sleep(0)
    gate.set()
    r1, r2, r3 = await asyncio.gather(first, second, third)
    # Same account: one Steam call. Different account: its own call.
    assert calls.count("76561198000000000") == 1
    assert calls.count("76561198000000001") == 1
    assert r1["personaname"] == r2["personaname"] == r3["personaname"] == "Coalesced"

    # A later fetch starts fresh (the completed task was cleaned up).
    result = await main_module._fetch_steam_profile("76561198000000000")
    assert result["personaname"] == "Coalesced"
    assert calls.count("76561198000000000") == 2
