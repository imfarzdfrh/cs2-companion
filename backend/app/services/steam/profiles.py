import httpx
from app.core.config import settings


async def profile(steam_id, transport=None):
    if not settings.steam_api_key:
        return {"personaname": "Steam player", "avatarfull": ""}
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            response = await client.get(
                "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/",
                params={"key": settings.steam_api_key, "steamids": steam_id},
            )
            response.raise_for_status()
            players = response.json().get("response", {}).get("players", [])
    except (httpx.HTTPError, ValueError):
        # The request URL contains the Steam API key. Never propagate the
        # original exception (its message/traceback carries the URL) into
        # callers or logs; surface a generic failure instead. Callers treat
        # profile availability as optional and keep the verified identity.
        raise RuntimeError("Steam profile unavailable") from None
    return (
        players[0]
        if players
        else {"personaname": "Private player", "avatarfull": ""}
    )
