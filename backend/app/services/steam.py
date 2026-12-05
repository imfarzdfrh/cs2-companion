from datetime import datetime, timezone
from urllib.parse import urlencode
import re
import httpx
from fastapi import HTTPException
from app.core.config import settings

ENDPOINT = "https://steamcommunity.com/openid/login"
NS = "http://specs.openid.net/auth/2.0"


def login_url(callback: str) -> str:
    return ENDPOINT + "?" + urlencode({
        "openid.ns": NS, "openid.mode": "checkid_setup",
        "openid.return_to": callback, "openid.realm": settings.app_origin + "/",
        "openid.identity": NS + "/identifier_select",
        "openid.claimed_id": NS + "/identifier_select",
    })


def verify(params: dict[str, str], callback: str, transport=None) -> str:
    required = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce", "assoc_handle"}
    if (params.get("openid.ns") != NS or params.get("openid.mode") != "id_res"
            or params.get("openid.op_endpoint") != ENDPOINT
            or params.get("openid.return_to") != callback
            or not required.issubset(set(params.get("openid.signed", "").split(",")))):
        raise HTTPException(400, "Invalid Steam callback")
    identity = params.get("openid.claimed_id", "")
    if identity != params.get("openid.identity") or not re.fullmatch(
            r"https://steamcommunity.com/openid/id/[0-9]{17}", identity):
        raise HTTPException(400, "Invalid Steam identity")
    try:
        nonce = datetime.strptime(params["openid.response_nonce"][:20], "%Y-%m-%dT%H:%M:%SZ")
        if abs((datetime.now(timezone.utc) - nonce.replace(tzinfo=timezone.utc)).total_seconds()) > 300:
            raise ValueError()
    except (ValueError, KeyError):
        raise HTTPException(400, "Invalid or expired Steam nonce") from None
    data = {k: v for k, v in params.items() if k.startswith("openid.")}
    data["openid.mode"] = "check_authentication"
    try:
        with httpx.Client(timeout=8, transport=transport) as client:
            response = client.post(ENDPOINT, data=data)
            response.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, "Steam verification unavailable") from None
    if "is_valid:true" not in response.text.splitlines():
        raise HTTPException(401, "Steam verification rejected")
    return identity.rsplit("/", 1)[1]


def display_profile(steam_id: str) -> tuple[str, str]:
    if not settings.steam_api_key:
        return "Steam player", ""
    try:
        with httpx.Client(timeout=5) as client:
            result = client.get("https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/",
                                params={"key": settings.steam_api_key, "steamids": steam_id})
            result.raise_for_status()
            player = result.json()["response"]["players"][0]
            nickname = str(player.get("personaname") or "Steam player")[:120]
            avatar = str(player.get("avatarfull") or "")[:500]
            return nickname, avatar if avatar.startswith("https://") else ""
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return "Steam player", ""
