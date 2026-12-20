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
