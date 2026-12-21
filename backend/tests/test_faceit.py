import httpx
import pytest
from fastapi import HTTPException
from app.services.faceit.client import FaceitClient


@pytest.mark.asyncio
async def test_player_response_and_cache():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.path == "/data/v4/players"
        return httpx.Response(
            200, json={"player_id": "test", "games": {"cs2": {"faceit_elo": 1500}}}
        )

    client = FaceitClient("test-key", httpx.MockTransport(handler))
    first = await client.get("players", {"game": "cs2"})
    first["player_id"] = "mutated"
    second = await client.get("players", {"game": "cs2"})
    assert second["player_id"] == "test"
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expected", [(401, 502), (403, 502), (404, 404), (429, 503), (500, 503)]
)
async def test_errors(status, expected):
    client = FaceitClient(
        "test",
        httpx.MockTransport(
            lambda r: httpx.Response(status, headers={"Retry-After": "0"}, json={})
        ),
    )
    with pytest.raises(HTTPException) as error:
        await client.get("players")
    assert error.value.status_code == expected


@pytest.mark.asyncio
async def test_retry_recovers():
    calls = []

    def handler(request):
        calls.append(request)
        return (
            httpx.Response(429, headers={"Retry-After": "0"})
            if len(calls) == 1
            else httpx.Response(200, json={"items": []})
        )

    client = FaceitClient("test", httpx.MockTransport(handler))
    assert await client.get("players/test/history", {"offset": 20, "limit": 20}) == {
        "items": []
    }
    assert len(calls) == 2
    assert calls[1].url.params["offset"] == "20"


@pytest.mark.asyncio
async def test_invalid_json():
    client = FaceitClient(
        "test", httpx.MockTransport(lambda r: httpx.Response(200, text="invalid"))
    )
    with pytest.raises(HTTPException) as error:
        await client.get("players")
    assert error.value.status_code == 502


@pytest.mark.asyncio
async def test_missing_credentials():
    with pytest.raises(HTTPException) as error:
        await FaceitClient("").get("players")
    assert error.value.status_code == 503


def test_match_normalization_preserves_unknown_elo():
    from app.services.faceit.matches import normalize_details

    record = {
        "match_id": "m",
        "results": {"winner": "faction1", "score": {"faction1": 13, "faction2": 9}},
        "teams": {"faction1": {"roster": [{"player_id": "p"}]}},
        "voting": {"map": {"pick": ["de_dust2"]}},
    }
    result = normalize_details(record, {"rounds": []}, "p")
    assert result["result"] == "Victory"
    assert result["map"] == "de_dust2"
    assert result["eloChange"] is None
    assert result["players"] == []


@pytest.mark.asyncio
async def test_statistics_accepts_mixed_faceit_lifetime_values(monkeypatch):
    from app.services.faceit import statistics

    async def get(path, params=None):
        assert path == "players/faceit-player/stats/cs2"
        return {
            "lifetime": {
                "Average K/D Ratio": "1.24",
                "Win Rate %": 56,
                "Average Headshots %": 48.5,
                "Matches": 248,
                "Current Win Streak": None,
                "Recent Results": [1, 0, 1, 1, 0],
                "Unknown nested value": {"some": "data"},
            },
            "segments": [{"type": "Map", "stats": {"Matches": "5"}}],
        }

    monkeypatch.setattr(statistics.faceit, "get", get)
    result = await statistics.statistics("faceit-player")
    assert result["kd"] == "1.24"
    assert result["winRate"] == "56"
    assert result["hs"] == "48.5"
    assert result["matches"] == "248"
    assert result["streak"] is None
    assert len(result["maps"]) == 1


@pytest.mark.asyncio
async def test_statistics_does_not_render_non_scalar_metrics(monkeypatch):
    from app.services.faceit import statistics

    async def get(path, params=None):
        return {"lifetime": {"Matches": [123], "Win Rate %": True}, "segments": []}

    monkeypatch.setattr(statistics.faceit, "get", get)
    result = await statistics.statistics("faceit-player")
    assert result["matches"] is None
    assert result["winRate"] is None


def test_statistics_rejects_malformed_container():
    from app.services.faceit.statistics import validate

    with pytest.raises(HTTPException) as error:
        validate({"lifetime": [], "segments": []})
    assert error.value.status_code == 502


@pytest.mark.asyncio
async def test_history_map_enrichment_handles_missing_stats(monkeypatch):
    from app.services.faceit import matches

    async def match_stats(match_id, ttl=None):
        if match_id == 'missing':
            raise HTTPException(404, 'not found')
        return {'rounds': [{'round_stats': {'Map': 'de_inferno'}}]}

    monkeypatch.setattr(matches, 'statistics', match_stats)
    result = await matches.history_maps([{'match_id': 'match-1'}, {'match_id': 'missing'}])
    assert result == {'match-1': 'de_inferno'}
    assert matches.played_map({'rounds': [
        {'round_stats': {'Map': 'de_inferno'}}, {'round_stats': {'Map': 'de_mirage'}}
    ]}) is None


def test_history_retains_roster_and_match_result():
    from app.services.faceit import matches

    item = matches.validate({'items': [{
        'match_id': 'match-1', 'finished_at': 1700000000,
        'results': {'winner': 'faction1', 'score': {'faction1': 13, 'faction2': 9}},
        'teams': {'faction1': {'players': [{'player_id': 'player'}]}, 'faction2': {'players': []}},
    }]})['items'][0]
    assert matches.history_result(item, 'player') == 'Victory'
    assert matches.history_result(item, 'unknown') is None


def test_match_detail_prefers_played_map_over_voting_identifier():
    from app.services.faceit.matches import normalize_details
    record = {'voting': {'map': {'pick': ['opaque-map-id']}}, 'teams': {}, 'results': {}}
    result = normalize_details(record, {'rounds': [{'round_stats': {'Map': 'de_mirage'}, 'teams': []}]}, 'player')
    assert result['map'] == 'de_mirage'


@pytest.mark.asyncio
async def test_map_segments_keep_only_scalar_stats(monkeypatch):
    from app.services.faceit import statistics

    async def get(path, params=None):
        return {
            "lifetime": {},
            "segments": [
                {
                    "type": "Map",
                    "label": "de_mirage",
                    "stats": {
                        "Matches": "12",
                        "Win Rate %": 57,
                        "Nested": {"a": 1},
                        "Flag": True,
                        "List": [1, 2],
                    },
                }
            ],
        }

    monkeypatch.setattr(statistics.faceit, "get", get)
    result = await statistics.statistics("faceit-player")
    assert result["maps"] == [
        {
            "type": "Map",
            "label": "de_mirage",
            "stats": {"Matches": "12", "Win Rate %": "57"},
        }
    ]


def test_player_game_fields_are_strictly_validated():
    from fastapi import HTTPException as FastAPIHTTPException
    from app.services.faceit.players import validate

    def payload(**game):
        return {"player_id": "p", "nickname": "P", "games": {"cs2": game}}

    ok = validate(payload(skill_level=8, faceit_elo=1842))
    assert ok["games"]["cs2"] == {"skill_level": 8, "faceit_elo": 1842}
    assert validate(payload(skill_level=10, faceit_elo=0))["games"]["cs2"]["skill_level"] == 10

    for bad in (
        {"faceit_elo": "1842"},
        {"faceit_elo": 1842.0},
        {"faceit_elo": True},
        {"faceit_elo": -1},
        {"skill_level": 11},
        {"skill_level": "8"},
        {"skill_level": 8.0},
    ):
        with pytest.raises(FastAPIHTTPException) as error:
            validate(payload(**bad))
        assert error.value.status_code == 502
