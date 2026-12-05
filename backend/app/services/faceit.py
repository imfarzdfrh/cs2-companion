import math
import time
from urllib.parse import quote
import httpx
from fastapi import HTTPException
from app.core.config import settings
from app.api.contracts import Stats, Match, MatchDetail, PlayerLine

BASE = "https://open.faceit.com/data/v4/"


class Faceit:
    def __init__(self, key: str, transport=None):
        self.key = key
        self.client = httpx.Client(base_url=BASE, timeout=httpx.Timeout(6, connect=3),
                                   headers={"Authorization": "Bearer " + key}, transport=transport)

    def close(self):
        self.client.close()

    def get(self, path: str, params=None) -> dict:
        if not self.key:
            raise HTTPException(503, "FACEIT is not configured")
        for attempt in range(2):
            try:
                response = self.client.get(path, params=params)
            except httpx.RequestError:
                if attempt == 0:
                    continue
                raise HTTPException(502, "FACEIT is unreachable") from None
            if response.status_code == 404:
                raise HTTPException(404, "FACEIT record not found")
            if response.status_code == 429:
                raise HTTPException(503, "FACEIT rate limit reached", headers={"Retry-After": "30"})
            if response.status_code >= 500 and attempt == 0:
                time.sleep(0.2)
                continue
            if not response.is_success:
                raise HTTPException(502, "FACEIT request failed")
            try:
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError()
                return payload
            except ValueError:
                raise HTTPException(502, "Invalid FACEIT response") from None
        raise HTTPException(502, "FACEIT request failed")

    def player(self, player_id: str):
        return self.get("players/" + quote(player_id, safe=""))

    def by_steam(self, steam_id: str):
        data = self.get("players", {"game": "cs2", "game_player_id": steam_id})
        player_id = data.get("player_id")
        if not isinstance(player_id, str) or not player_id or len(player_id) > 100:
            raise HTTPException(502, "Invalid FACEIT player")
        return player_id

    def stats(self, player_id: str):
        player = self.player(player_id)
        lifetime = obj(self.get("players/" + quote(player_id, safe="") + "/stats/cs2").get("lifetime"))
        game = obj(obj(player.get("games")).get("cs2"))
        return Stats(elo=integer(game.get("faceit_elo")), level=integer(game.get("skill_level")),
                     kd=number(lifetime.get("Average K/D Ratio")),
                     winRate=number(lifetime.get("Win Rate %")), hs=number(lifetime.get("Average Headshots %")),
                     matches=integer(lifetime.get("Matches")))

    def history(self, player_id: str, offset: int, limit: int):
        data = self.get("players/" + quote(player_id, safe="") + "/history",
                        {"game": "cs2", "offset": offset, "limit": limit})
        items = data.get("items")
        if not isinstance(items, list):
            raise HTTPException(502, "Invalid FACEIT history")
        return [normalize_match(item, player_id) for item in items]

    def match_record(self, match_id: str):
        return self.get("matches/" + quote(match_id, safe=""))

    def detail(self, match_id: str, player_id: str):
        record = self.match_record(match_id)
        match = normalize_match(record, player_id)
        try:
            stats = self.get("matches/" + quote(match_id, safe="") + "/stats")
        except HTTPException as error:
            if error.status_code != 404:
                raise
            stats = {}
        players = []
        for round_ in arr(stats.get("rounds")):
            round_ = obj(round_)
            map_name = string(obj(round_.get("round_stats")).get("Map"))
            for team in arr(round_.get("teams")):
                for player in arr(obj(team).get("players")):
                    player = obj(player)
                    pid = string(player.get("player_id"))
                    if not pid:
                        continue
                    values = obj(player.get("player_stats"))
                    players.append(PlayerLine(id=pid, nickname=string(player.get("nickname")) or "Player",
                        map=map_name, kills=integer(values.get("Kills")), deaths=integer(values.get("Deaths")),
                        assists=integer(values.get("Assists")), kd=number(values.get("K/D Ratio"))))
        return MatchDetail(**match.model_dump(), players=players)


def obj(value):
    return value if isinstance(value, dict) else {}


def arr(value):
    return value if isinstance(value, list) else []


def string(value):
    return value if isinstance(value, str) and value else None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError, OverflowError):
        return None


def integer(value):
    result = number(value)
    return int(result) if result is not None and result.is_integer() and abs(result) < 2**53 else None


def participants(record: dict) -> dict[str, str]:
    return {pid: faction for faction, team in obj(record.get("teams")).items()
            for player in arr(obj(team).get("roster"))
            if (pid := string(obj(player).get("player_id")))}


def normalize_match(value, player_id: str) -> Match:
    record = obj(value)
    match_id = string(record.get("match_id"))
    if not match_id:
        raise HTTPException(502, "Invalid FACEIT match")
    results = obj(record.get("results"))
    faction = participants(record).get(player_id)
    winner = string(results.get("winner"))
    picked = arr(obj(obj(record.get("voting")).get("map")).get("pick"))
    score = {k: n for k, v in obj(results.get("score")).items() if (n := integer(v)) is not None}
    return Match(id=match_id, map=string(picked[0]) if picked else None,
                 result=("Victory" if faction == winner else "Defeat") if faction and winner else None,
                 score=score or None, status=string(record.get("status")),
                 date=integer(record.get("finished_at")) or integer(record.get("started_at")))


def provider(request):
    return request.app.state.faceit
