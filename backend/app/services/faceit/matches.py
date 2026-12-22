import asyncio
from pydantic import ValidationError
from fastapi import HTTPException
from .schemas import History
from urllib.parse import quote
from .client import faceit
from .statistics import scalar_stat

# FACEIT keys both `teams` and `results.score` by these two sides.
FACTIONS = ("faction1", "faction2")


async def history(player_id, offset=0, limit=20):
    return validate(
        await faceit.get(
            f"players/{quote(player_id, safe='')}/history",
            {"game": "cs2", "offset": offset, "limit": limit},
        )
    )


async def details(match_id):
    return await faceit.get(f"matches/{quote(match_id, safe='')}")


async def statistics(match_id, ttl=None):
    return await faceit.get(f"matches/{quote(match_id, safe='')}/stats", ttl=ttl)


async def statistics_or_empty(match_id):
    """Match statistics, or none when FACEIT has no statistics record (404).

    The match record (status, score, date) stays viewable without them, as
    expected for a forfeited or cancelled match. Other errors still propagate.
    """
    try:
        return await statistics(match_id)
    except HTTPException as error:
        if error.status_code != 404:
            raise
        return {"rounds": []}


async def detail_bundle(match_id):
    """Fetch match record + statistics concurrently (bounded by the client)."""
    return await asyncio.gather(details(match_id), statistics_or_empty(match_id))


def validate(data):
    try:
        return History.model_validate(data).model_dump()
    except ValidationError:
        raise HTTPException(502, "Invalid FACEIT History response") from None


def played_map(stats):
    """Read the actual played map from match statistics, not the map voting pool."""
    rounds = stats.get("rounds")
    if not isinstance(rounds, list):
        return None
    maps = []
    for round_ in rounds:
        round_stats = round_.get("round_stats") if isinstance(round_, dict) else None
        name = round_stats.get("Map") if isinstance(round_stats, dict) else None
        maps.append(name.strip() if isinstance(name, str) else "")
    # A series can contain multiple maps; do not pretend the first one is the
    # whole match, and do not assume an unnamed map equals the named one.
    if len(set(maps)) != 1:
        return None
    return maps[0] or None


async def history_maps(items):
    """Enrich at most 20 rows, bounded in concurrency and time; history still works on failure.

    Duplicate match IDs are fetched once, and non-finished items are skipped
    (they have no played-map statistics, so fetching would only burn upstream
    quota on a 404). Only items explicitly marked FINISHED request the long
    (1 hour) stats TTL. The client additionally gates that TTL on payload
    completeness (see client.match_stats_complete): a finished match whose
    statistics are still publishing is cached only briefly, so a later
    request picks the completed payload up instead of serving the partial
    one for an hour. Items with unknown status use the short default TTL,
    since the match may still be live.
    """
    semaphore = asyncio.Semaphore(4)

    async def fetch(item):
        try:
            async with semaphore:
                status = item.get("status")
                ttl = (
                    3600
                    if isinstance(status, str) and status.strip().upper() == "FINISHED"
                    else None
                )
                return await statistics(item["match_id"], ttl=ttl)
        except (HTTPException, ValueError, TypeError):
            return None

    seen = set()
    selected = []
    for item in items:
        match_id = item.get("match_id")
        if not match_id or match_id in seen:
            continue
        status = item.get("status")
        if isinstance(status, str) and status.strip() and status.strip().upper() != "FINISHED":
            continue
        seen.add(match_id)
        selected.append(item)
        if len(selected) >= 20:
            break
    tasks = [asyncio.create_task(fetch(item)) for item in selected]
    try:
        done, pending = await asyncio.wait(tasks, timeout=7) if tasks else (set(), set())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        return {
            item["match_id"]: played_map(task.result())
            for item, task in zip(selected, tasks)
            if task in done and not task.cancelled() and task.exception() is None
            and isinstance(task.result(), dict)
        }
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()


def player_side(teams, player_id):
    """The faction whose member list contains the player, else None.

    History rows list members under `players`, match records under `roster`.
    This membership is the only evidence of which `score` entry is the
    player's: round counts and the winner say nothing about ownership. A
    player listed on both sides is unknown rather than guessed.
    """
    if not isinstance(teams, dict) or not player_id:
        return None
    sides = []
    for side in FACTIONS:
        team = teams.get(side)
        if not isinstance(team, dict):
            continue
        members = [
            member
            for key in ("players", "roster")
            if isinstance(team.get(key), list)
            for member in team[key]
        ]
        if any(isinstance(m, dict) and m.get("player_id") == player_id for m in members):
            sides.append(side)
    return sides[0] if len(sides) == 1 else None


def match_result(winner, side):
    """Victory/Defeat only when both the player's side and the winner are known."""
    if side is None or winner not in FACTIONS:
        return None
    return "Victory" if winner == side else "Defeat"


def history_result(item, player_id):
    winner = (item.get("results") or {}).get("winner")
    return match_result(winner, player_side(item.get("teams"), player_id))


def normalize_details(record, stats, player_id):
    results = record.get("results") or {}
    score = results.get("score") or {}
    picked = record.get("voting", {}).get("map", {}).get("pick", [])
    rows = []
    # FACEIT calls each map of a series a "round"; number them so that the same
    # map played twice is not merged into one scoreboard.
    for map_number, round_ in enumerate(stats.get("rounds") or [], start=1):
        for team in round_.get("teams", []):
            for player in team.get("players", []):
                data = player.get("player_stats") or {}
                rows.append(
                    {
                        "id": player.get("player_id"),
                        "nickname": player.get("nickname"),
                        "map": round_.get("round_stats", {}).get("Map"),
                        "mapNumber": map_number,
                        # Blank provider values are missing, never zero.
                        "kills": scalar_stat(data.get("Kills")),
                        "deaths": scalar_stat(data.get("Deaths")),
                        "assists": scalar_stat(data.get("Assists")),
                        "kd": scalar_stat(data.get("K/D Ratio")),
                        "hs": scalar_stat(data.get("Headshots %")),
                    }
                )
    side = player_side(record.get("teams"), player_id)
    return {
        "source": "faceit",
        "id": record.get("match_id"),
        "map": played_map(stats) or (picked[0] if len(picked) == 1 and isinstance(picked[0], str) and picked[0].startswith(("de_", "cs_")) else None),
        "result": match_result(results.get("winner"), side),
        "playerSide": side,
        "status": record.get("status"),
        "score": score,
        "date": record.get("finished_at") or record.get("started_at"),
        "players": rows,
        "eloChange": None,
        "timeline": None,
    }
