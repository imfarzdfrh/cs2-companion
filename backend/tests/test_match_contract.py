"""Which `score` entry belongs to the signed-in player.

`playerSide` comes from team membership only. Round counts and the winner say
nothing about ownership, so these cases deliberately include scores where the
player's side is the lower number, or where no side can be established.
"""

import pytest
from fastapi import HTTPException

from app.services.faceit import matches


def team(*ids, key="players"):
    return {key: [{"player_id": player_id} for player_id in ids]}


def history_item(winner=None, score=None, faction1=("rival",), faction2=("me",)):
    results = {}
    if winner is not None:
        results["winner"] = winner
    if score is not None:
        results["score"] = score
    return {"results": results, "teams": {"faction1": team(*faction1), "faction2": team(*faction2)}}


@pytest.mark.parametrize(
    "winner,score",
    [
        # Regulation, overtime, map count of a series, and a forfeit in which
        # the winning side has fewer rounds than the losing side.
        ("faction2", {"faction1": 7, "faction2": 13}),
        ("faction2", {"faction1": 17, "faction2": 19}),
        ("faction2", {"faction1": 1, "faction2": 2}),
        ("faction2", {"faction1": 8, "faction2": 5}),
    ],
)
def test_side_comes_from_membership_not_from_the_numbers(winner, score):
    item = history_item(winner, score)
    assert matches.player_side(item["teams"], "me") == "faction2"
    assert matches.player_side(item["teams"], "rival") == "faction1"
    assert matches.history_result(item, "me") == "Victory"
    assert matches.history_result(item, "rival") == "Defeat"


@pytest.mark.parametrize("winner", [None, "", "tie", "draw", "faction3", 2])
def test_an_unknown_winner_is_not_a_defeat(winner):
    item = history_item(winner, {"faction1": 1, "faction2": 1})
    # Ownership is still known; only the result is not.
    assert matches.player_side(item["teams"], "me") == "faction2"
    assert matches.history_result(item, "me") is None


@pytest.mark.parametrize(
    "teams",
    [
        None,
        [],
        {},
        {"faction1": None, "faction2": "bad"},
        {"faction1": team("rival"), "faction2": team("someone")},
        # Listed on both sides: unknown rather than a guess.
        {"faction1": team("me"), "faction2": team("me")},
        # Sides FACEIT does not document cannot be matched to `score` keys.
        {"alpha": team("me"), "beta": team("rival")},
        {"faction1": {"players": "me"}},
    ],
)
def test_unestablished_membership_has_no_side(teams):
    assert matches.player_side(teams, "me") is None
    assert matches.history_result({"teams": teams, "results": {"winner": "faction1"}}, "me") is None


def test_history_players_and_record_roster_are_both_read():
    assert matches.player_side({"faction1": team("me", key="roster")}, "me") == "faction1"
    mixed = {"faction2": {"players": [], "roster": [{"player_id": "me"}]}}
    assert matches.player_side(mixed, "me") == "faction2"


def round_(map_name, *players):
    stats = {} if map_name is None else {"Map": map_name}
    return {"round_stats": stats, "teams": [{"players": list(players)}]}


def line(player_id="me", **stats):
    return {"player_id": player_id, "nickname": player_id, "player_stats": stats}


def record(**overrides):
    return {
        "match_id": "m",
        "status": "FINISHED",
        "results": {"winner": "faction1", "score": {"faction1": 2, "faction2": 1}},
        "teams": {"faction1": team("me", key="roster"), "faction2": team("rival", key="roster")},
        **overrides,
    }


def test_details_expose_the_side_and_number_each_map_of_a_series():
    stats = {
        "rounds": [
            round_("de_mirage", line(Kills="20")),
            round_("de_mirage", line(Kills="11")),
            round_("de_nuke", line(Kills="14")),
        ]
    }
    result = matches.normalize_details(record(), stats, "me")
    assert result["playerSide"] == "faction1"
    assert result["result"] == "Victory"
    # The same map played twice stays two separate scoreboards.
    assert [(p["mapNumber"], p["map"], p["kills"]) for p in result["players"]] == [
        (1, "de_mirage", "20"),
        (2, "de_mirage", "11"),
        (3, "de_nuke", "14"),
    ]
    assert result["map"] is None


def test_details_for_a_match_the_player_was_not_in_have_no_side():
    result = matches.normalize_details(record(), {"rounds": []}, "spectator")
    assert result["playerSide"] is None
    assert result["result"] is None
    assert result["score"] == {"faction1": 2, "faction2": 1}


def test_blank_or_missing_player_statistics_are_not_zero():
    stats = {
        "rounds": [
            round_(
                "de_nuke",
                line(Kills="", Deaths="   ", Assists=0, **{"K/D Ratio": None}),
                {"player_id": "rival", "nickname": "rival"},
                {"player_id": "idle", "nickname": "idle", "player_stats": None},
            )
        ]
    }
    rows = matches.normalize_details(record(), stats, "me")["players"]
    assert rows[0]["kills"] is None
    assert rows[0]["deaths"] is None
    assert rows[0]["assists"] == "0"  # a real zero survives
    assert rows[0]["kd"] is None
    assert rows[0]["hs"] is None
    for row in rows[1:]:
        assert [row[k] for k in ("kills", "deaths", "assists", "kd", "hs")] == [None] * 5


@pytest.mark.parametrize(
    "names,expected",
    [
        (["de_mirage"], "de_mirage"),
        (["de_mirage", "de_mirage"], "de_mirage"),
        (["de_mirage", "de_nuke"], None),
        (["de_mirage", None], None),
        ([None], None),
        ([], None),
    ],
)
def test_match_map_is_named_only_when_every_map_agrees(names, expected):
    assert matches.played_map({"rounds": [round_(name) for name in names]}) == expected


@pytest.mark.asyncio
async def test_a_match_without_statistics_keeps_its_record(monkeypatch):
    async def details(_match_id):
        return record(results={"winner": "faction1", "score": {"faction1": 1, "faction2": 0}})

    async def statistics(_match_id, ttl=None):
        raise HTTPException(404, "FACEIT record not found")

    monkeypatch.setattr(matches, "details", details)
    monkeypatch.setattr(matches, "statistics", statistics)
    found, stats = await matches.detail_bundle("m")
    result = matches.normalize_details(found, stats, "me")
    assert result["players"] == []
    assert result["playerSide"] == "faction1"
    assert result["score"] == {"faction1": 1, "faction2": 0}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [502, 503])
async def test_other_statistics_failures_still_fail(monkeypatch, status):
    async def details(_match_id):
        return record()

    async def statistics(_match_id, ttl=None):
        raise HTTPException(status, "FACEIT temporarily unavailable; retry later")

    monkeypatch.setattr(matches, "details", details)
    monkeypatch.setattr(matches, "statistics", statistics)
    with pytest.raises(HTTPException) as error:
        await matches.detail_bundle("m")
    assert error.value.status_code == status
