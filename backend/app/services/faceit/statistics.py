import math
from pydantic import ValidationError
from fastapi import HTTPException
from .schemas import Statistics
from urllib.parse import quote
from .client import faceit


def scalar_stat(value):
    """FACEIT may include lists and numbers; expose only displayable scalar metrics."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return str(value)
    return None


def _scalar_segments(segments):
    """Copy lifetime segments, keeping only scalar displayable stat values.

    FACEIT segment shapes are provider-defined (per-map segments included);
    values that are lists/objects/bools are dropped rather than passed
    through for the UI to guess at. Missing metrics stay missing.
    """
    cleaned = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        copy = dict(segment)
        stats = segment.get("stats")
        if isinstance(stats, dict):
            copy["stats"] = {
                key: scalar
                for key, value in stats.items()
                if (scalar := scalar_stat(value)) is not None
            }
        cleaned.append(copy)
    return cleaned


async def statistics(player_id):
    raw = await faceit.get(f"players/{quote(player_id, safe='')}/stats/cs2")
    raw = validate(raw)
    lifetime = raw.get("lifetime", {})
    return {
        "source": "faceit",
        "kd": scalar_stat(lifetime.get("Average K/D Ratio")),
        "winRate": scalar_stat(lifetime.get("Win Rate %")),
        "hs": scalar_stat(lifetime.get("Average Headshots %")),
        "matches": scalar_stat(lifetime.get("Matches")),
        "streak": scalar_stat(lifetime.get("Current Win Streak")),
        "maps": _scalar_segments(raw.get("segments", [])),
    }


def validate(data):
    try:
        return Statistics.model_validate(data).model_dump()
    except ValidationError:
        raise HTTPException(502, "Invalid FACEIT Statistics response") from None
