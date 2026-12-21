"""Sensitive data must never reach logs or propagated exception text.

Steam profile lookups put the API key in the request URL, and uvicorn access
logs record request paths. These tests pin the safe behaviour of both.
"""

import logging

import httpx
import pytest

from app.main import AuthAccessLogFilter
from app.services.steam import profiles

SECRET = "steam-secret-key-for-test"


@pytest.fixture
def steam_key(monkeypatch):
    monkeypatch.setattr(profiles.settings, "steam_api_key", SECRET)


@pytest.mark.asyncio
async def test_profile_http_error_does_not_leak_key(steam_key, caplog):
    def handler(request):
        assert request.url.params["key"] == SECRET
        return httpx.Response(500, json={})

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(RuntimeError) as error:
            await profiles.profile(
                "76561198000000000", httpx.MockTransport(handler)
            )
    assert SECRET not in str(error.value)
    assert SECRET not in caplog.text


@pytest.mark.asyncio
async def test_profile_network_error_does_not_leak_key(steam_key, caplog):
    def handler(request):
        raise httpx.ConnectError(
            f"failed for key={SECRET}", request=request
        )

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(RuntimeError) as error:
            await profiles.profile(
                "76561198000000000", httpx.MockTransport(handler)
            )
    assert SECRET not in str(error.value)
    assert SECRET not in caplog.text


@pytest.mark.asyncio
async def test_profile_success_unchanged(steam_key):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "response": {
                    "players": [
                        {"personaname": "Real", "avatarfull": "https://x.test/a"}
                    ]
                }
            },
        )

    result = await profiles.profile(
        "76561198000000000", httpx.MockTransport(handler)
    )
    assert result["personaname"] == "Real"


def _access_record(path):
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg='%s - "%s %s HTTP/%s" %s',
        args=(("127.0.0.1", 1234), "GET", path, "1.1", 307),
        exc_info=None,
    )


def test_access_log_filter_redacts_steam_callback_query():
    record = _access_record(
        "/v1/auth/steam/callback?state=single-use-secret&openid.identity=x"
    )
    assert AuthAccessLogFilter().filter(record) is True
    assert "state=single-use-secret" not in record.args[2]
    assert "openid.identity" not in record.args[2]
    assert record.args[2].endswith("/v1/auth/steam/callback?[redacted]")


def test_access_log_filter_leaves_other_paths_unchanged():
    path = "/v1/me?days=30"
    record = _access_record(path)
    assert AuthAccessLogFilter().filter(record) is True
    assert record.args[2] == path


# --- SQLAlchemy parameter hygiene (round-2 review) ---

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.main import app, buckets, database_error_handler
from app.models import database as database_module
from app.models.database import Session as SessionRow
from app.models.database import User, db_session


def test_sqlalchemy_logging_is_configured_to_hide_parameters():
    # Engine/pool loggers print bound parameters at INFO/DEBUG; they are
    # pinned to WARNING and echo is off with hide_parameters on, so no
    # session/CSRF-adjacent value can reach the logs through SQLAlchemy.
    assert logging.getLogger("sqlalchemy.engine").level == logging.WARNING
    assert logging.getLogger("sqlalchemy.pool").level == logging.WARNING
    assert database_module.engine.echo is False
    assert database_module.engine.hide_parameters is True


@pytest.mark.asyncio
async def test_database_error_handler_never_echoes_parameters(caplog):
    secret = "csrf-secret-that-must-not-leak"
    error = IntegrityError(
        "INSERT INTO sessions (token_hash, user_id, csrf) VALUES (?, ?, ?)",
        {"csrf": secret},
        Exception("UNIQUE constraint failed"),
    )
    assert secret in str(error)  # the raw exception really would leak it
    with caplog.at_level(logging.WARNING):
        response = await database_error_handler(None, error)
    assert response.status_code == 500
    assert secret not in response.body.decode()
    assert "IntegrityError" in caplog.text  # class name only is logged
    assert secret not in caplog.text


class _FailingSession:
    """Minimal stand-in whose commit raises a parameter-bearing DB error."""

    def get(self, model, _pk):
        if model.__name__ == "Session":
            return SessionRow(
                token_hash="x",
                user_id=1,
                csrf="csrf-ok",
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        return User(
            id=1,
            steam_id="76561198000000000",
            nickname="Test",
            faceit_id=None,
            settings={},
        )

    def add(self, _obj):
        pass

    def commit(self):
        raise IntegrityError(
            "UPDATE users SET faceit_id = ? WHERE id = ?",
            {"csrf": "csrf-secret-that-must-not-leak"},
            Exception("boom"),
        )


def test_database_failure_at_endpoint_returns_generic_500(monkeypatch, caplog):
    # Failure injection through a real endpoint: the DB error (whose text
    # embeds a CSRF-shaped parameter) must surface neither in the response
    # nor in any log line.
    from app.services.faceit import players

    async def lookup(_steam_id):
        return {"player_id": "faceit-a"}

    monkeypatch.setattr(players, "by_steam", lookup)

    def override():
        yield _FailingSession()

    app.dependency_overrides[db_session] = override
    buckets.clear()
    try:
        with TestClient(app) as client:
            client.cookies.set("cs2_session", "token")
            with caplog.at_level(logging.WARNING):
                response = client.post(
                    "/v1/accounts/faceit", headers={"x-csrf-token": "csrf-ok"}
                )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 500
    assert response.json() == {"detail": "Database error"}
    assert "csrf-secret-that-must-not-leak" not in response.text
    assert "csrf-secret-that-must-not-leak" not in caplog.text
    assert "faceit_id" not in caplog.text  # no SQL text either
