from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
import httpx
import pytest
from fastapi import HTTPException
from app.api.security import SESSION_COOKIE
from app.services import steam
from test_contracts import client

HEADERS = {"X-CSRF-Token": "test-csrf"}


def test_cross_origin_mutation_rejected(client):
    client.cookies.set(SESSION_COOKIE, "test-token")
    result = client.put("/api/v2/favorites/ak47-redline",
                        headers={**HEADERS, "Origin": "https://untrusted.example"})
    assert result.status_code == 403
    assert client.get("/api/v2/favorites").json() == []


def test_export_and_delete_require_authentication_and_confirmation(client):
    assert client.get("/api/v2/account/export").status_code == 401
    client.cookies.set(SESSION_COOKIE, "test-token")
    assert client.put("/api/v2/favorites/ak47-redline", headers=HEADERS).status_code == 200
    exported = client.get("/api/v2/account/export").json()
    assert exported["account"]["steamId"] == "76561198000000000"
    assert exported["favorites"] == ["ak47-redline"]
    assert "test-token" not in str(exported)
    assert "test-csrf" not in str(exported)
    assert client.request("DELETE", "/api/v2/account", json={"confirmation": "DELETE"}).status_code == 403
    assert client.request("DELETE", "/api/v2/account", json={"confirmation": "wrong"}, headers=HEADERS).status_code == 422
    assert client.request("DELETE", "/api/v2/account", json={"confirmation": "DELETE"}, headers=HEADERS).status_code == 200
    assert client.get("/api/v2/session").json() == {"user": None}
    assert client.get("/api/v2/account/export").status_code == 401


def test_browser_bound_login_and_replay_rejection(client, monkeypatch):
    monkeypatch.setattr(steam, "verify", lambda params, callback: "76561198000000001")
    monkeypatch.setattr(steam, "display_profile", lambda steam_id: ("Test login", ""))
    login = client.get("/api/v2/auth/steam", follow_redirects=False)
    assert login.status_code == 303
    assert urlsplit(login.headers["location"]).hostname == "steamcommunity.com"
    callback = parse_qs(urlsplit(login.headers["location"]).query)["openid.return_to"][0]
    target = urlsplit(callback)
    path = target.path + "?" + target.query
    result = client.get(path, follow_redirects=False)
    assert result.status_code == 303
    assert client.get("/api/v2/session").json()["user"]["nickname"] == "Test login"
    assert client.get(path, follow_redirects=False).status_code == 400


def valid_openid_params(callback):
    identity = "https://steamcommunity.com/openid/id/76561198000000001"
    return {
        "openid.ns": steam.NS, "openid.mode": "id_res",
        "openid.op_endpoint": steam.ENDPOINT, "openid.return_to": callback,
        "openid.claimed_id": identity, "openid.identity": identity,
        "openid.response_nonce": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "sample",
        "openid.assoc_handle": "test", "openid.sig": "test",
        "openid.signed": "op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
    }


def test_steam_server_verification_contract():
    callback = "http://localhost:3000/api/v2/auth/steam/callback?state=test"
    params = valid_openid_params(callback)

    def verify_request(request):
        assert str(request.url) == steam.ENDPOINT
        assert b"check_authentication" in request.content
        return httpx.Response(200, text="ns:http://specs.openid.net/auth/2.0\nis_valid:true\n")

    assert steam.verify(params, callback, httpx.MockTransport(verify_request)) == "76561198000000001"
    with pytest.raises(HTTPException) as error:
        steam.verify(params, callback + "-invalid", httpx.MockTransport(verify_request))
    assert error.value.status_code == 400
    with pytest.raises(HTTPException) as error:
        steam.verify(params, callback, httpx.MockTransport(lambda _: httpx.Response(200, text="is_valid:false")))
    assert error.value.status_code == 401


def test_steam_expired_nonce():
    callback = "http://localhost:3000/api/v2/auth/steam/callback?state=test"
    params = valid_openid_params(callback)
    params["openid.response_nonce"] = "2000-01-01T00:00:00Zold"
    with pytest.raises(HTTPException) as error:
        steam.verify(params, callback)
    assert error.value.status_code == 400
