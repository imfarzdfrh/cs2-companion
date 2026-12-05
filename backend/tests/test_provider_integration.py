from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import httpx
from sqlalchemy import select
from app.api import webhook
from app.api.security import SESSION_COOKIE, digest
from app.models.database import User, Notification, Snapshot, Session, db_session
from app.services.faceit import Faceit, normalize_match
from app.workers import sync
from test_contracts import client

STEAM_ID = "76561198000000000"
PLAYER = "player-1"
HEADERS = {"X-CSRF-Token": "test-csrf"}


def history_record():
    # Synthetic fixture shaped like the official history schema, not copied live data.
    return {"match_id": "match-1", "status": "FINISHED", "finished_at": 1760000000,
            "teams": {"faction1": {"players": [{"player_id": "other"}]},
                      "faction2": {"players": [{"player_id": PLAYER}]}},
            "results": {"winner": "faction2", "score": {"faction1": 8, "faction2": 13}}}


def match_record():
    record = history_record()
    record["teams"] = {key: {"roster": team["players"]} for key, team in record["teams"].items()}
    return record


def test_history_uses_documented_players_field():
    result = normalize_match(history_record(), PLAYER)
    assert result.result == "Victory"
    assert list(result.score.values()) == [13, 8]
    assert result.map is None
    record = history_record()
    record["results"]["winner"] = "unknown"
    assert normalize_match(record, PLAYER).result is None


def test_authenticated_routes_and_provider_cache(client):
    calls = []

    def handler(request):
        assert request.headers["Authorization"] == "Bearer fixture-key"
        path = request.url.path.removeprefix("/data/v4")
        calls.append(path)
        if path == "/players":
            assert request.url.params["game_player_id"] == STEAM_ID
            return httpx.Response(200, json={"player_id": PLAYER, "games": {"cs2": {"game_player_id": STEAM_ID}}})
        if path == "/players/" + PLAYER:
            return httpx.Response(200, json={"player_id": PLAYER, "games": {"cs2": {"faceit_elo": 1842, "skill_level": 8}}})
        if path.endswith("/stats/cs2"):
            return httpx.Response(200, json={"lifetime": {"Average K/D Ratio": "1.24", "Win Rate %": "56", "Average Headshots %": "999", "Matches": "248"}})
        if path.endswith("/history"):
            assert request.url.params["offset"] == "0"
            return httpx.Response(200, json={"items": [history_record()]})
        if path == "/matches/match-1":
            return httpx.Response(200, json=match_record())
        if path == "/matches/match-1/stats":
            return httpx.Response(200, json={"rounds": [{"round_stats": {"Map": "de_mirage"}, "teams": [{"players": [
                {"player_id": PLAYER, "nickname": "Test player", "player_stats": {"Kills": "26", "Deaths": "18", "Assists": "7", "K/D Ratio": "1.44"}}
            ]}]}]})
        return httpx.Response(404)

    client.app.state.faceit.close()
    client.app.state.faceit = Faceit("fixture-key", httpx.MockTransport(handler))
    client.cookies.set(SESSION_COOKIE, "test-token")
    linked = client.put("/api/v2/account/faceit", headers=HEADERS)
    assert linked.status_code == 200 and linked.json()["faceitId"] == PLAYER
    stats = client.get("/api/v2/stats").json()
    assert stats["source"] == "faceit" and stats["elo"] == 1842 and stats["kd"] == 1.24
    assert stats["winRate"] == 56 and stats["hs"] is None
    assert client.get("/api/v2/stats").json() == stats
    assert calls.count("/players/" + PLAYER) == 1
    assert calls.count("/players/" + PLAYER + "/stats/cs2") == 1
    matches = client.get("/api/v2/matches?limit=1").json()
    assert matches["items"][0]["result"] == "Victory" and matches["nextOffset"] == 1
    detail = client.get("/api/v2/matches/match-1").json()
    assert detail["map"] == "de_mirage"
    assert detail["players"][0]["kills"] == 26


def test_wrong_association_is_rejected(client):
    client.app.state.faceit.close()
    client.app.state.faceit = Faceit("fixture-key", httpx.MockTransport(lambda _: httpx.Response(
        200, json={"player_id": PLAYER, "games": {"cs2": {"game_player_id": "76561198000000099"}}})))
    client.cookies.set(SESSION_COOKIE, "test-token")
    assert client.put("/api/v2/account/faceit", headers=HEADERS).status_code == 502
    assert client.get("/api/v2/session").json()["user"]["faceitId"] is None


def test_webhook_delivery_deduplicates_and_isolates_users(client, monkeypatch):
    local = contextmanager(client.app.dependency_overrides[db_session])
    monkeypatch.setattr(webhook, "SessionLocal", local)
    monkeypatch.setattr(webhook.settings, "faceit_webhook_secret", "fixture-secret")
    with local() as db:
        user = db.scalar(select(User).where(User.steam_id == STEAM_ID))
        user.faceit_id = PLAYER
        db.add(User(steam_id="76561198000000099", faceit_id="not-participating"))
        db.commit()
    client.app.state.faceit.close()
    client.app.state.faceit = Faceit("fixture-key", httpx.MockTransport(lambda _: httpx.Response(200, json=match_record())))
    event = {"event": "match_status_finished", "payload": {"id": "match-1"}}
    headers = {"X-Faceit-Secret": "fixture-secret"}
    assert client.post("/api/v2/webhooks/faceit", json=event, headers=headers).status_code == 200
    assert client.post("/api/v2/webhooks/faceit", json=event, headers=headers).status_code == 200
    assert client.post("/api/v2/webhooks/faceit", content=b"a" * 65537, headers=headers).status_code == 413
    client.cookies.set(SESSION_COOKIE, "test-token")
    notices = client.get("/api/v2/notifications").json()
    assert len(notices) == 1
    with local() as db:
        records = db.scalars(select(Notification)).all()
        assert len(records) == 1 and records[0].event_id == "match_status_finished:match-1"
    assert client.put("/api/v2/notifications/" + str(notices[0]["id"]) + "/read", headers=HEADERS).status_code == 200
    assert client.get("/api/v2/notifications").json()[0]["read"] is True


def test_worker_records_once_and_cleans_expired_session(client, monkeypatch):
    local = contextmanager(client.app.dependency_overrides[db_session])
    with local() as db:
        user = db.scalar(select(User).where(User.steam_id == STEAM_ID))
        user.faceit_id = PLAYER
        db.add(Session(token_hash=digest("expired"), user_id=user.id, csrf="expired",
                       expires=datetime.now(timezone.utc) - timedelta(days=1)))
        db.commit()
        engine = db.get_bind()
    monkeypatch.setattr(sync, "engine", engine)
    monkeypatch.setattr(sync, "SessionLocal", local)

    class FixtureProvider:
        def player(self, _):
            return {"games": {"cs2": {"faceit_elo": 1842}}}

    sync.sync_once(FixtureProvider())
    sync.sync_once(FixtureProvider())
    with local() as db:
        rows = db.scalars(select(Snapshot)).all()
        assert len(rows) == 1 and rows[0].elo == 1842
        assert db.get(Session, digest("expired")) is None
        assert len(db.scalars(select(Notification)).all()) == 1
