import math
import re
import time
from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from urllib.parse import quote
import httpx
from fastapi import HTTPException
from app.api.contracts import Stats, Match, MatchDetail, PlayerLine

BASE = "https://open.faceit.com/data/v4/"
CACHE_SIZE = 256
PUBLIC_TTL = 30


def identifier(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise HTTPException(502, "Invalid FACEIT identifier")
    return quote(value, safe="")


class Faceit:
    def __init__(self, key: str, transport=None):
        self.key = key
        self._cache = OrderedDict()
        self._lock = RLock()
        self.client = httpx.Client(base_url=BASE, timeout=httpx.Timeout(6, connect=3),
                                   headers={"Authorization": "Bearer " + key}, transport=transport)

    def close(self):
        self.client.close()

    def get(self, path: str, params=None, cache_ttl: int = 0) -> dict:
        if not self.key:
            raise HTTPException(503, "FACEIT is not configured")
        cache_key = (path, tuple(sorted((params or {}).items())))
        if cache_ttl:
            with self._lock:
                cached = self._cache.get(cache_key)
                if cached and cached[0] > time.monotonic():
                    self._cache.move_to_end(cache_key)
                    return deepcopy(cached[1])
                self._cache.pop(cache_key, None)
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
                if cache_ttl:
                    with self._lock:
                        self._cache[cache_key] = (time.monotonic() + cache_ttl, deepcopy(payload))
                        self._cache.move_to_end(cache_key)
                        while len(self._cache) > CACHE_SIZE:
                            self._cache.popitem(last=False)
                return payload
            except ValueError:
                raise HTTPException(502, "Invalid FACEIT response") from None
        raise HTTPException(502, "FACEIT request failed")

    def player(self, player_id: str):
        return self.get("players/" + identifier(player_id), cache_ttl=PUBLIC_TTL)

    def by_steam(self, steam_id: str):
        data = self.get("players", {"game": "cs2", "game_player_id": steam_id})
        player_id = data.get("player_id")
        identifier(player_id)
        game_id = obj(obj(data.get("games")).get("cs2")).get("game_player_id")
        if game_id is not None and str(game_id) != steam_id:
            raise HTTPException(502, "FACEIT association did not match the verified Steam identity")
        return player_id

    def stats(self, player_id: str):
        player = self.player(player_id)
        lifetime = obj(self.get("players/" + identifier(player_id) + "/stats/cs2", cache_ttl=PUBLIC_TTL).get("lifetime"))
        game = obj(obj(player.get("games")).get("cs2"))
        return Stats(elo=nonnegative_integer(game.get("faceit_elo")), level=nonnegative_integer(game.get("skill_level")),
                     kd=nonnegative_number(lifetime.get("Average K/D Ratio")),
                     winRate=percentage(lifetime.get("Win Rate %")), hs=percentage(lifetime.get("Average Headshots %")),
                     matches=nonnegative_integer(lifetime.get("Matches")))

    def history(self, player_id: str, offset: int, limit: int):
        data = self.get("players/" + identifier(player_id) + "/history",
                        {"game": "cs2", "offset": offset, "limit": limit}, cache_ttl=PUBLIC_TTL)
        items = data.get("items")
        if not isinstance(items, list):
            raise HTTPException(502, "Invalid FACEIT history")
        return [normalize_match(item, player_id) for item in items]

    def match_record(self, match_id: str, cache_ttl: int = 0):
        # Webhook participant resolution calls this with caching disabled.
        record = self.get("matches/" + identifier(match_id), cache_ttl=cache_ttl)
        if record.get("match_id") != match_id:
            raise HTTPException(502, "FACEIT returned a different match")
        return record

    def detail(self, match_id: str, player_id: str):
        record = self.match_record(match_id, cache_ttl=PUBLIC_TTL)
        match = normalize_match(record, player_id)
        try:
            stats = self.get("matches/" + identifier(match_id) + "/stats", cache_ttl=PUBLIC_TTL)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            stats = {}
        players = []
        maps = set()
        for round_ in arr(stats.get("rounds")):
            round_ = obj(round_)
            map_name = string(obj(round_.get("round_stats")).get("Map"))
            if map_name:
                maps.add(map_name)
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
        if match.map is None and len(maps) == 1:
            match.map = next(iter(maps))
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


def nonnegative_number(value):
    result = number(value)
    return result if result is not None and result >= 0 else None


def nonnegative_integer(value):
    result = integer(value)
    return result if result is not None and result >= 0 else None


def percentage(value):
    if isinstance(value, str):
        value = value.strip().removesuffix("%")
    result = nonnegative_number(value)
    return result if result is not None and result <= 100 else None


def participants(record: dict) -> dict[str, str]:
    # History entries use teams.*.players; match detail entries use teams.*.roster.
    return {pid: faction for faction, team in obj(record.get("teams")).items()
            for player in (arr(obj(team).get("roster")) or arr(obj(team).get("players")))
            if (pid := string(obj(player).get("player_id")))}


def normalize_match(value, player_id: str) -> Match:
    record = obj(value)
    match_id = string(record.get("match_id"))
    identifier(match_id)
    results = obj(record.get("results"))
    teams = obj(record.get("teams"))
    faction = participants(record).get(player_id)
    winner = string(results.get("winner"))
    winning_faction = winner if winner in teams else next(
        (key for key, team in teams.items() if winner and obj(team).get("team_id") == winner), None
    )
    picked = arr(obj(obj(record.get("voting")).get("map")).get("pick"))
    score = {k: n for k, v in obj(results.get("score")).items() if (n := nonnegative_integer(v)) is not None}
    if faction in score:
        score = {faction: score[faction], **{k: v for k, v in score.items() if k != faction}}
    return Match(id=match_id, map=string(picked[0]) if picked else None,
                 result=("Victory" if faction == winning_faction else "Defeat") if faction and winning_faction else None,
                 score=score or None, status=string(record.get("status")),
                 date=integer(record.get("finished_at")) or integer(record.get("started_at")))

