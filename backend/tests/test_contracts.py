from datetime import datetime, timedelta, timezone
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.main import create_app
from app.models.database import Base, User, Session, db_session
from app.api.security import digest, SESSION_COOKIE
from app.services.faceit import Faceit, normalize_match


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine)
    with maker() as db:
        user = User(steam_id="76561198000000000")
        db.add(user)
        db.flush()
        db.add(Session(token_hash=digest("test-token"), csrf="test-csrf", user_id=user.id,
                       expires=datetime.now(timezone.utc) + timedelta(hours=1)))
        db.commit()
    def override():
        with maker() as db:
            yield db
    app = create_app()
    app.dependency_overrides[db_session] = override
    with TestClient(app) as test:
        yield test
    engine.dispose()


def test_session_and_csrf(client):
    assert client.get("/api/v2/session").json() == {"user": None}
    assert client.get("/api/v2/stats").status_code == 401
    client.cookies.set(SESSION_COOKIE, "test-token")
    assert client.get("/api/v2/session").json()["user"]["steamId"] == "76561198000000000"
    assert client.put("/api/v2/favorites/ak47-redline").status_code == 403
    headers = {"X-CSRF-Token": "test-csrf"}
    assert client.put("/api/v2/favorites/ak47-redline", headers=headers).status_code == 200
    assert client.put("/api/v2/favorites/ak47-redline", headers=headers).status_code == 200
    assert client.get("/api/v2/favorites").json() == ["ak47-redline"]
    assert client.post("/api/v2/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/v2/session").json() == {"user": None}


def test_missing_faceit_and_callback(client):
    client.cookies.set(SESSION_COOKIE, "test-token")
    assert client.get("/api/v2/stats").status_code == 409
    assert client.get("/api/v2/auth/steam/callback?state=bad").status_code == 400
    assert client.post("/api/v2/webhooks/faceit", json={}).status_code == 401


def test_match_contract():
    record = {"match_id": "id", "teams": {"faction1": {"roster": [{"player_id": "p"}]}},
              "results": {"winner": "faction1", "score": {"faction1": "13", "faction2": 9}},
              "voting": {"map": {"pick": ["de_mirage"]}}}
    match = normalize_match(record, "p")
    assert match.result == "Victory" and match.map == "de_mirage"
    assert match.score == {"faction1": 13, "faction2": 9}
    assert normalize_match({"match_id": "other"}, "p").result is None


def test_provider_boundary():
    def handle(request):
        assert request.headers["Authorization"] == "Bearer test"
        return httpx.Response(429)
    service = Faceit("test", httpx.MockTransport(handle))
    try:
        with pytest.raises(HTTPException) as error:
            service.player("player")
        assert error.value.status_code == 503
    finally:
        service.close()


def test_catalog_uses_real_skin_ids_and_local_images(client):
    items = client.get("/api/v2/catalog").json()
    assert [(item["id"], item["name"]) for item in items] == [
        ("ak47-redline", "AK-47 | Redline"),
        ("awp-asiimov", "AWP | Asiimov"),
        ("m4a1s-printstream", "M4A1-S | Printstream"),
    ]
    assert all(item["image"] == "/skins/" + item["id"] + ".png" for item in items)
    client.cookies.set(SESSION_COOKIE, "test-token")
    assert client.put("/api/v2/favorites/amber", headers={"X-CSRF-Token": "test-csrf"}).status_code == 404
