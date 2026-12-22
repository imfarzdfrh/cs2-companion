from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.main import app, buckets
from app.core.config import settings
from app.models.database import Base, User, Session, db_session
from app.api.security import digest


@pytest.fixture
def client(tmp_path, monkeypatch):
    # File-backed (not shared-memory) so the stats endpoint's
    # worker-thread recording session and the request session use
    # independent connections, exactly as in production.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'api.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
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
    # /v1/stats records via a worker-thread session from SessionLocal.
    monkeypatch.setattr("app.main.SessionLocal", factory)
    buckets.clear()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_health_and_capabilities(client):
    assert client.get("/health").json() == {"status": "ok"}
    result = client.get("/v1/capabilities").json()
    assert "demo" not in result
    assert not hasattr(settings, "demo_mode")
    assert result["steam"] is True
    assert result["matchCompanion"]["status"] == "unsupported"
    assert result["matchCompanion"]["canAccept"] is False


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/v1/me"),
        ("GET", "/v1/favorites"),
        ("GET", "/v1/stats"),
        ("GET", "/v1/snapshots"),
        ("GET", "/v1/matches"),
        ("GET", "/v1/matches/1-00000000"),
        ("GET", "/v1/catalog"),
        ("GET", "/v1/notifications"),
        ("PUT", "/v1/settings"),
        ("POST", "/v1/auth/logout"),
        ("GET", "/v1/accounts/faceit"),
        ("POST", "/v1/accounts/faceit"),
        ("DELETE", "/v1/accounts/faceit"),
        ("PUT", "/v1/favorites/ak47-redline"),
        ("DELETE", "/v1/favorites/ak47-redline"),
        ("POST", "/v1/notifications/1/read"),
    ],
)
def test_auth_required(client, method, path):
    assert client.request(method, path, json={}).status_code == 401


def test_csrf_and_favorite_persistence(client):
    client.cookies.set("cs2_session", "token")
    assert client.put("/v1/favorites/ak47-redline").status_code == 403
    headers = {"x-csrf-token": "csrf"}
    assert client.put("/v1/favorites/ak47-redline", headers=headers).status_code == 200
    assert client.get("/v1/favorites").json() == ["ak47-redline"]
    assert client.put("/v1/favorites/ak47-redline", headers=headers).status_code == 200
    assert client.get("/v1/favorites").json() == ["ak47-redline"]
    assert client.put("/v1/favorites/unknown", headers=headers).status_code == 404
    assert client.delete("/v1/favorites/ak47-redline", headers=headers).status_code == 200
    assert client.get("/v1/favorites").json() == []


def test_settings_and_logout(client):
    client.cookies.set("cs2_session", "token")
    headers = {"x-csrf-token": "csrf"}
    assert (
        client.put(
            "/v1/settings", headers=headers, json={"theme": "purple"}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/v1/settings", headers=headers, json={"theme": "light", "sound": False}
        ).status_code
        == 200
    )
    assert client.get("/v1/me").json()["settings"]["sound"] is False
    assert client.post("/v1/auth/logout", headers=headers).status_code == 200
    client.cookies.set("cs2_session", "token")
    assert client.get("/v1/me").status_code == 401


def test_no_fabricated_inventory(client):
    client.cookies.set("cs2_session", "token")
    data = client.get("/v1/catalog").json()
    assert all(i["price"] is None and i["owned"] is False for i in data["items"])


def test_callback_rejects_missing_state(client):
    response = client.get(
        "/v1/auth/steam/callback?state=fake", follow_redirects=False
    )
    assert response.status_code == 307
    assert response.headers["location"].endswith(
        "/welcome?auth_error=invalid"
    )


def test_webhook_requires_secret(client):
    assert client.post("/v1/webhooks/faceit", json={}).status_code == 401


def test_no_cross_user_notification_access(client):
    client.cookies.set("cs2_session", "token")
    assert (
        client.post(
            "/v1/notifications/999/read", headers={"x-csrf-token": "csrf"}
        ).status_code
        == 404
    )


def test_rate_limit(client):
    for _ in range(120):
        assert client.get("/v1/capabilities").status_code == 200
    assert client.get("/v1/capabilities").status_code == 429


def test_steam_login_callback_creates_real_session(client, monkeypatch):
    from urllib.parse import parse_qs, urlparse
    from app.services.steam import auth, profiles

    async def verify(params, return_to):
        assert params["state"] in return_to
        return "76561198000000000"

    async def profile(steam_id):
        assert steam_id == "76561198000000000"
        return {"personaname": "Real Player", "avatarfull": "https://example.test/avatar"}

    monkeypatch.setattr(auth, "verify", verify)
    monkeypatch.setattr(profiles, "profile", profile)
    start = client.get("/v1/auth/steam", follow_redirects=False)
    steam_query = parse_qs(urlparse(start.headers["location"]).query)
    state = parse_qs(urlparse(steam_query["openid.return_to"][0]).query)["state"][0]
    assert client.cookies.get("cs2_login") == state
    response = client.get(f"/v1/auth/steam/callback?state={state}", follow_redirects=False)
    assert response.status_code == 307
    location = urlparse(response.headers["location"])
    assert location.netloc == urlparse(settings.mobile_url).netloc
    assert location.path == "/"
    session_token = client.cookies.get("cs2_session")
    me = client.get("/v1/me")
    assert me.json()["nickname"] == "Real Player"
    assert session_token and session_token not in me.text
    replay = client.get(
        f"/v1/auth/steam/callback?state={state}", follow_redirects=False
    )
    assert replay.status_code == 307
    assert replay.headers["location"].endswith("/welcome?auth_error=invalid")
    assert state not in replay.headers["location"]
    assert client.get("/v1/me").status_code == 200
    # The user's original session remains valid and no second session was issued.
    assert client.get("/v1/me").json()["steamId"] == "76561198000000000"


def test_faceit_association_and_real_stats(client, monkeypatch):
    from app.services.faceit import players, statistics

    async def lookup(steam_id):
        assert steam_id == "76561198000000000"
        return {"player_id": "faceit-player"}

    async def player(player_id):
        assert player_id == "faceit-player"
        return {"nickname": "Faceit Player", "games": {"cs2": {"faceit_elo": 1842, "skill_level": 8}}}

    async def stats(player_id):
        assert player_id == "faceit-player"
        return {"source": "faceit", "kd": "1.24", "winRate": "56", "hs": "48", "matches": "248", "streak": "3", "maps": []}

    monkeypatch.setattr(players, "by_steam", lookup)
    monkeypatch.setattr(players, "player", player)
    monkeypatch.setattr(statistics, "statistics", stats)
    client.cookies.set("cs2_session", "token")
    assert client.get("/v1/stats").status_code == 409
    assert client.post("/v1/accounts/faceit").status_code == 403
    response = client.post("/v1/accounts/faceit", headers={"x-csrf-token": "csrf"})
    assert response.status_code == 200
    assert response.json()["faceitId"] == "faceit-player"
    assert client.get("/v1/me").json()["faceitId"] == "faceit-player"
    data = client.get("/v1/stats").json()
    assert (data["source"], data["elo"], data["level"], data["kd"]) == ("faceit", 1842, 8, "1.24")
    assert client.delete("/v1/accounts/faceit", headers={"x-csrf-token": "csrf"}).status_code == 200
    assert client.get("/v1/stats").status_code == 409


def test_faceit_level_available_when_lifetime_stats_not_found(client, monkeypatch):
    from fastapi import HTTPException
    from app.services.faceit import players, statistics

    async def lookup(_steam_id):
        return {"player_id": "faceit-player"}

    async def player(_player_id):
        return {"games": {"cs2": {"faceit_elo": 1000, "skill_level": 3}}}

    async def missing_stats(_player_id):
        raise HTTPException(404, "FACEIT record not found")

    monkeypatch.setattr(players, "by_steam", lookup)
    monkeypatch.setattr(players, "player", player)
    monkeypatch.setattr(statistics, "statistics", missing_stats)
    client.cookies.set("cs2_session", "token")
    client.post("/v1/accounts/faceit", headers={"x-csrf-token": "csrf"})
    result = client.get("/v1/stats")
    assert result.status_code == 200
    assert result.json()["elo"] == 1000
    assert result.json()["level"] == 3
    assert result.json()["kd"] is None


def test_live_stats_records_one_snapshot_per_interval(client, monkeypatch):
    from app.services.faceit import players, statistics

    async def lookup(_steam_id):
        return {'player_id': 'faceit-player'}
    async def player(_player_id):
        return {'games': {'cs2': {'faceit_elo': 1450, 'skill_level': 6}}}
    async def stats(_player_id):
        return {'source': 'faceit', 'kd': None, 'winRate': None, 'hs': None, 'matches': None, 'streak': None, 'maps': []}

    monkeypatch.setattr(players, 'by_steam', lookup)
    monkeypatch.setattr(players, 'player', player)
    monkeypatch.setattr(statistics, 'statistics', stats)
    client.cookies.set('cs2_session', 'token')
    client.post('/v1/accounts/faceit', headers={'x-csrf-token': 'csrf'})
    assert client.get('/v1/stats').status_code == 200
    assert client.get('/v1/stats').status_code == 200
    history = client.get('/v1/snapshots?days=30').json()
    assert len(history) == 1
    assert history[0]['elo'] == 1450
    assert history[0]['date'].endswith('+00:00')


def test_match_history_includes_map_and_result(client, monkeypatch):
    from app.services.faceit import players, matches

    async def lookup(_steam_id):
        return {'player_id': 'faceit-player'}
    async def history(_player_id, offset, limit):
        return {'items': [
            {'match_id': 'm1', 'finished_at': 1700000000, 'status': 'FINISHED',
             'results': {'winner': 'faction1', 'score': {'faction1': 13, 'faction2': 8}},
             'teams': {'faction1': {'players': [{'player_id': 'faceit-player'}]}}},
        ]}
    async def match_stats(_match_id, ttl=None):
        return {'rounds': [{'round_stats': {'Map': 'de_inferno'}}]}

    monkeypatch.setattr(players, 'by_steam', lookup)
    monkeypatch.setattr(matches, 'history', history)
    monkeypatch.setattr(matches, 'statistics', match_stats)
    client.cookies.set('cs2_session', 'token')
    client.post('/v1/accounts/faceit', headers={'x-csrf-token': 'csrf'})
    response = client.get('/v1/matches')
    assert response.status_code == 200
    item = response.json()['items'][0]
    assert item['map'] == 'de_inferno'
    assert item['result'] == 'Victory'


def _link(client, monkeypatch):
    from app.services.faceit import players

    async def lookup(_steam_id):
        return {'player_id': 'faceit-player'}

    monkeypatch.setattr(players, 'by_steam', lookup)
    client.cookies.set('cs2_session', 'token')
    client.post('/v1/accounts/faceit', headers={'x-csrf-token': 'csrf'})


def test_faceit_account_reads_the_nickname_without_recording_a_snapshot(client, monkeypatch):
    from app.models.database import Snapshot
    from app.services.faceit import players, statistics

    lookups = []

    async def player(player_id):
        lookups.append(player_id)
        return {'nickname': 'public_name', 'games': {'cs2': {'faceit_elo': 1800}}}

    async def forbidden(_player_id):
        raise AssertionError('the nickname lookup must not request statistics')

    _link(client, monkeypatch)
    monkeypatch.setattr(players, 'player', player)
    monkeypatch.setattr(statistics, 'statistics', forbidden)
    response = client.get('/v1/accounts/faceit')
    assert response.status_code == 200
    assert response.json() == {'faceitId': 'faceit-player', 'nickname': 'public_name'}
    assert lookups == ['faceit-player']
    with next(app.dependency_overrides[db_session]()) as db:
        assert db.query(Snapshot).count() == 0


def test_faceit_account_requires_a_linked_account(client):
    client.cookies.set('cs2_session', 'token')
    assert client.get('/v1/accounts/faceit').status_code == 409


def test_faceit_account_without_a_nickname_reports_none(client, monkeypatch):
    from app.services.faceit import players

    async def player(_player_id):
        return {'nickname': ''}

    _link(client, monkeypatch)
    monkeypatch.setattr(players, 'player', player)
    assert client.get('/v1/accounts/faceit').json()['nickname'] is None


def test_history_and_detail_identify_the_players_side(client, monkeypatch):
    from app.services.faceit import matches

    teams = {
        'faction1': {'players': [{'player_id': 'rival'}]},
        'faction2': {'players': [{'player_id': 'faceit-player'}]},
    }

    async def history(_player_id, offset, limit):
        return {'items': [
            {'match_id': 'win', 'status': 'FINISHED', 'teams': teams,
             'results': {'winner': 'faction2', 'score': {'faction1': 8, 'faction2': 5}}},
            {'match_id': 'not-mine', 'status': 'CANCELLED', 'results': {}},
        ]}

    async def details(_match_id):
        return {'match_id': 'win', 'teams': teams,
                'results': {'winner': 'faction2', 'score': {'faction1': 8, 'faction2': 5}}}

    async def match_stats(_match_id, ttl=None):
        return {'rounds': []}

    _link(client, monkeypatch)
    monkeypatch.setattr(matches, 'history', history)
    monkeypatch.setattr(matches, 'details', details)
    monkeypatch.setattr(matches, 'statistics', match_stats)
    mine, other = client.get('/v1/matches').json()['items']
    # Added field; the provider's score object is passed through unchanged.
    assert mine['playerSide'] == 'faction2'
    assert mine['result'] == 'Victory'
    assert mine['score'] == {'faction1': 8, 'faction2': 5}
    assert other['playerSide'] is None
    assert other['result'] is None
    assert other['score'] is None
    detail = client.get('/v1/matches/win').json()
    assert detail['playerSide'] == 'faction2'
    assert detail['result'] == 'Victory'
