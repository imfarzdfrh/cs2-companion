"""Steam Web API profile lookup (persona name + avatar).

The Steam Web API key lives only in the backend settings and is never sent to
the browser or included in error messages/logs. A failed or incomplete lookup
must never invent a display name: callers keep the last verified profile data
for the account, and surface an explicit error/retry state when no valid name
has ever been observed for that SteamID64.
"""

import httpx

from app.core.config import settings

PROFILE_URL = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/"
# Bound matching the users.nickname column (migration 0003). Real Steam
# persona names are much shorter; long, Unicode and special-character names
# within this bound are preserved verbatim.
MAX_NAME_LENGTH = 255
MAX_AVATAR_LENGTH = 500


class ProfileUnavailable(RuntimeError):
    """Steam profile data could not be retrieved or contained no valid name.

    Deliberately carries no request URL, key or upstream response details.
    """


def clean_name(value):
    """Return a display-safe persona name, or None when unusable.

    Unicode, emoji, symbols and internal spacing are preserved verbatim; only
    surrounding whitespace is trimmed and the column length is bounded.
    """
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name:
        return None
    return name[:MAX_NAME_LENGTH]


def clean_avatar(value):
    """Return an https avatar URL within the storage bound, else an empty string.

    HTTPS-only: stored avatars are rendered as <img> sources on secure
    pages, and Steam's avatarfull URLs are https. An http value would be
    blocked as mixed content there and must never downgrade a secure page.
    """
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > MAX_AVATAR_LENGTH:
        return ""
    if not url.startswith("https://"):
        return ""
    return url


def _is_steam_id(value):
    text_value = str(value) if value is not None else ""
    return text_value.isdigit() and len(text_value) == 17


async def profile(steam_id, transport=None):
    if not settings.steam_api_key:
        raise ProfileUnavailable("Steam profile unavailable")
    if not _is_steam_id(steam_id):
        # Reject malformed identifiers before spending a Steam Web API call
        # (our quota and the key stay unused) or forwarding arbitrary params.
        raise ProfileUnavailable("Steam profile unavailable")
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            response = await client.get(
                PROFILE_URL,
                params={"key": settings.steam_api_key, "steamids": steam_id},
            )
            response.raise_for_status()
            payload = response.json()
    except Exception:
        # The request URL contains the Steam API key. Never propagate the
        # original exception (its message/traceback carries the URL) into
        # callers or logs; surface a generic failure instead. Callers treat
        # profile availability as optional and keep the last valid identity.
        raise ProfileUnavailable("Steam profile unavailable") from None

    data = payload.get("response") if isinstance(payload, dict) else None
    players = data.get("players") if isinstance(data, dict) else None
    if not isinstance(players, list):
        raise ProfileUnavailable("Steam profile unavailable")

    player = next(
        (
            item
            for item in players
            if isinstance(item, dict) and str(item.get("steamid", "")) == str(steam_id)
        ),
        None,
    )
    if player is None and len(players) == 1 and isinstance(players[0], dict):
        # Defensive compatibility with payloads that omit the redundant
        # steamid field: a single requested summarie still belongs to us.
        if "steamid" not in players[0]:
            player = players[0]
    if player is None:
        raise ProfileUnavailable("Steam profile unavailable")

    name = clean_name(player.get("personaname"))
    if not name:
        raise ProfileUnavailable("Steam profile unavailable")
    return {
        "personaname": name,
        "avatarfull": clean_avatar(player.get("avatarfull")),
    }
