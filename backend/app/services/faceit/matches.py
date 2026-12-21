import asyncio
from pydantic import ValidationError
from fastapi import HTTPException
from .schemas import History
from urllib.parse import quote
from .client import faceit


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


async def detail_bundle(match_id):
    """Fetch match record + statistics concurrently (bounded by the client)."""
    return await asyncio.gather(details(match_id), statistics(match_id))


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
        if not isinstance(round_, dict):
            continue
        round_stats = round_.get("round_stats")
        name = round_stats.get("Map") if isinstance(round_stats, dict) else None
        if isinstance(name, str) and name.strip():
            maps.append(name.strip())
    # A series can contain multiple maps; do not pretend the first one is the whole match.
    return maps[0] if maps and len(set(maps)) == 1 else None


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


def history_result(item, player_id):
    teams = item.get("teams") or {}
    if not isinstance(teams, dict):
        return None
    for key, team in teams.items():
        if not isinstance(team, dict):
            continue
        roster = team.get("players") or team.get("roster") or []
        if isinstance(roster, list) and any(isinstance(p, dict) and p.get("player_id") == player_id for p in roster):
            winner = (item.get("results") or {}).get("winner")
            if winner:
                return "Victory" if winner == key else "Defeat"
    return None


def normalize_details(record, stats, player_id):
    results = record.get("results") or {}
    score = results.get("score") or {}
    picked = record.get("voting", {}).get("map", {}).get("pick", [])
    rows = []
    for round_ in stats.get("rounds", []):
        for team in round_.get("teams", []):
            for player in team.get("players", []):
                data = player.get("player_stats", {})
                rows.append(
                    {
                        "id": player.get("player_id"),
                        "nickname": player.get("nickname"),
                        "map": round_.get("round_stats", {}).get("Map"),
                        "kills": data.get("Kills"),
                        "deaths": data.get("Deaths"),
                        "assists": data.get("Assists"),
                        "kd": data.get("K/D Ratio"),
                        "hs": data.get("Headshots %"),
                    }
                )
    team_id = next(
        (
            key
            for key, team in record.get("teams", {}).items()
            if any(p.get("player_id") == player_id for p in team.get("roster", []))
        ),
        None,
    )
    result = None
    if team_id and results.get("winner"):
        result = "Victory" if results["winner"] == team_id else "Defeat"
    return {
        "source": "faceit",
        "id": record.get("match_id"),
        "map": played_map(stats) or (picked[0] if len(picked) == 1 and isinstance(picked[0], str) and picked[0].startswith(("de_", "cs_")) else None),
        "result": result,
        "status": record.get("status"),
        "score": score,
        "date": record.get("finished_at") or record.get("started_at"),
        "players": rows,
        "eloChange": None,
        "timeline": None,
    }
