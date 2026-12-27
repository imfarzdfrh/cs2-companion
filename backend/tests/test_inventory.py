"""Steam inventory: paging, normalization, failures, caching and isolation.

Every record here is a trimmed copy of the shape of a real Steam response. It
exists only in these tests; the application has no built-in items.
"""

import asyncio
import gzip
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.security import digest
from app.main import app, buckets
from app.models.database import Base, Session, User, db_session
from app.services.steam import inventory
from app.services.steam.inventory import Entry, InventoryService, estimate_entry_size
from app.services.steam.inventory_client import (
    MAX_PAGES,
    RATE_LIMIT_COOLDOWN,
    InventoryError,
    SteamInventoryClient,
)
from app.services.steam.inventory_items import build_items, plain_text, summarize

ALICE = "76561198000000000"
BOB = "76561198000000001"


@pytest.fixture(autouse=True)
def authorized_provider(monkeypatch):
    """Activate the provider gate for one test.

    Every request in this module is answered by an in-process fixture, never
    by Steam. Authorization is granted here explicitly so the default path
    under test is the authorized one; the disabled and unauthorized paths
    have their own tests below.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", True, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", True, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_max_workers", 1, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_require_single_worker", True, raising=False)


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)


def tag(category, internal, name, color=None):
    value = {
        "category": category,
        "internal_name": internal,
        "localized_category_name": category,
        "localized_tag_name": name,
    }
    return {**value, "color": color} if color else value


def description(classid, name, type_tag, **extra):
    return {
        "appid": 730,
        "classid": str(classid),
        "instanceid": "0",
        "icon_url": "i0CoZ81Ui0m-9KwlBY1L_18",
        "name": name,
        "market_name": name,
        "market_hash_name": name,
        "type": type_tag[1],
        "tradable": 1,
        "marketable": 1,
        "tags": [tag("Type", *type_tag), tag("Quality", "normal", "Normal")],
        **extra,
    }


def asset(assetid, classid, amount="1"):
    return {
        "appid": 730,
        "contextid": "2",
        "assetid": str(assetid),
        "classid": str(classid),
        "instanceid": "0",
        "amount": amount,
    }


RIFLE = ("CSGO_Type_Rifle", "Rifle")
AK = description(
    1,
    "AK-47 | Redline",
    RIFLE,
    market_hash_name="AK-47 | Redline (Field-Tested)",
    type="Classified Rifle",
    descriptions=[
        {"type": "html", "value": "Exterior: Field-Tested", "name": "exterior_wear"},
        {"type": "html", "value": " ", "name": "blank"},
        {"type": "html", "value": "<b>Bold</b> &amp; <script>x()</script>safe", "color": "99ccff"},
    ],
    actions=[{"link": "steam://run/730//+csgo_econ_action_preview%20%propid:6%", "name": "Inspect"}],
    tags=[
        tag("Type", *RIFLE),
        tag("Weapon", "weapon_ak47", "AK-47"),
        tag("Quality", "normal", "Normal"),
        tag("Rarity", "Rarity_Legendary_Weapon", "Classified", "d32ce6"),
        tag("Exterior", "WearCategory2", "Field-Tested"),
    ],
)
AK_PROPERTIES = {
    "assetid": "10",
    "asset_properties": [
        {"propertyid": 1, "int_value": "125", "name": "Pattern Template"},
        {"propertyid": 2, "float_value": "0.230505988001823425", "name": "Wear Rating"},
        {"propertyid": 6, "string_value": "7B6BE8F3", "name": "Item Certificate"},
    ],
}


def page(assets, descriptions=(), cursor=None, total=None, **extra):
    body = {
        "assets": list(assets),
        "descriptions": list(descriptions),
        "total_inventory_count": total if total is not None else len(assets),
        "success": 1,
        **extra,
    }
    if cursor:
        body |= {"more_items": 1, "last_assetid": str(cursor)}
    return httpx.Response(200, json=body)


def make(handler, date_fn=None):
    """A service whose Steam is ``handler`` and whose clock does not wait."""
    clock = Clock()
    calls = []

    def record(request):
        calls.append(request)
        result = handler(request, len(calls))
        if isinstance(result, Exception):
            raise result
        return result

    client = SteamInventoryClient(httpx.MockTransport(record), clock, clock.sleep, date_fn)
    return InventoryService(client, clock), calls, clock


def one_item(request, count):
    return page([asset(10, 1)], [AK], asset_properties=[AK_PROPERTIES])


# --- Retrieval and paging ---------------------------------------------------


async def test_single_page_maps_every_field():
    service, calls, _ = make(one_item)
    result = await service.get(ALICE)
    assert str(calls[0].url) == (
        f"https://steamcommunity.com/inventory/{ALICE}/730/2?l=english&count=2000"
    )
    assert "cookie" not in calls[0].headers and "key" not in calls[0].url.params
    assert (result.status, result.stale, result.steamId) == ("complete", False, ALICE)
    item = result.items[0]
    assert (item.assetId, item.classId, item.instanceId) == ("10", "1", "0")
    assert (item.name, item.category, item.weaponType) == ("AK-47 | Redline", "weapon", "AK-47")
    assert (item.rarity, item.rarityColor, item.rarityRank) == ("Classified", "#d32ce6", 5)
    assert (item.exterior, item.statTrak, item.souvenir) == ("Field-Tested", False, False)
    assert (item.tradable, item.marketable, item.quantity) == (True, True, 1)
    assert item.patternTemplate == 125
    assert item.wearRating == pytest.approx(0.2305, abs=1e-4)
    assert item.inspectLink == "steam://run/730//+csgo_econ_action_preview%207B6BE8F3"
    assert item.marketUrl.endswith("/730/AK-47%20%7C%20Redline%20%28Field-Tested%29")
    assert item.imageUrl.startswith("https://community.fastly.steamstatic.com/economy/image/")
    assert [line.text for line in item.descriptions] == ["Exterior: Field-Tested", "Bold & safe"]


async def test_pages_follow_the_cursor_and_merge_duplicates():
    def handler(request, count):
        cursor = request.url.params.get("start_assetid")
        if cursor is None:
            # Fewer items than asked for, yet not the last page.
            return page([asset(10, 1), asset(9, 1)], [AK], cursor=8, total=4)
        assert cursor == "8"
        return page([asset(9, 1), asset(7, 2), asset(6, 3)], [description(2, "Case", RIFLE)], total=4)

    service, calls, _ = make(handler)
    result = await service.get(ALICE)
    assert len(calls) == 2
    assert [item.assetId for item in result.items] == ["10", "9", "7", "6"]
    # A description from page one still applies to page two.
    assert result.items[1].name == "AK-47 | Redline"
    # An asset without a description is listed, with nothing made up.
    assert result.items[3].name is None and result.items[3].category == "other"
    assert result.summary.undescribedAssets == 1
    assert result.status == "complete"


async def test_empty_page_with_more_items_continues():
    def handler(request, count):
        return page([], cursor=5, total=1) if count == 1 else one_item(request, count)

    service, calls, _ = make(handler)
    assert len((await service.get(ALICE)).items) == 1
    assert len(calls) == 2


@pytest.mark.parametrize("cursor", ["8", None, "../../x"])
async def test_unusable_cursor_stops_as_partial(cursor):
    def handler(request, count):
        return page([asset(count, 1)], [AK], total=99, more_items=1, last_assetid=cursor)

    service, calls, _ = make(handler)
    result = await service.get(ALICE)
    assert (result.status, result.partialReason) == ("partial", "repeated_cursor")
    assert len(calls) <= 2


async def test_page_limit_is_partial():
    service, calls, _ = make(lambda r, n: page([asset(n, 1)], [AK], cursor=n, total=9999))
    result = await service.get(ALICE)
    assert len(calls) == MAX_PAGES
    assert (result.status, result.partialReason) == ("partial", "page_limit")


async def test_failure_on_a_later_page_keeps_the_first_ones():
    def handler(request, count):
        return page([asset(10, 1)], [AK], cursor=9, total=5) if count == 1 else httpx.Response(429)

    service, _, _ = make(handler)
    result = await service.get(ALICE)
    assert (result.status, result.partialReason) == ("partial", "steam_rate_limited")
    assert len(result.items) == 1 and result.reportedCount == 5


@pytest.mark.parametrize(
    "body",
    [
        {"total_inventory_count": 0, "success": 1, "rwgrsn": -2},
        {"assets": [], "descriptions": [], "total_inventory_count": 0, "success": 1},
    ],
)
async def test_empty_inventory(body):
    service, _, _ = make(lambda r, n: httpx.Response(200, json=body))
    result = await service.get(ALICE)
    assert result.status == "complete" and result.items == []
    assert result.summary.totalQuantity == 0


async def test_unlisted_items_are_reported():
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [AK], total=4))
    assert (await service.get(ALICE)).hiddenCount == 3


# --- Failures ---------------------------------------------------------------


async def failure(handler):
    service, calls, clock = make(handler)
    with pytest.raises(InventoryError) as error:
        await service.get(ALICE)
    return error.value, calls, clock


async def test_private_inventory_is_not_retried():
    error, calls, _ = await failure(lambda r, n: httpx.Response(403, text="null"))
    assert (error.code, error.status_code, len(calls)) == ("inventory_private", 409, 1)


async def test_blocked_server_is_not_called_private():
    error, _, _ = await failure(lambda r, n: httpx.Response(403, text="<html>Access Denied"))
    assert error.code == "inventory_refused_unknown"


async def test_empty_403_body_is_not_confirmed_private():
    """An empty or JSON-object 403 body does not identify a private inventory."""
    for body in ("", '{"error": "blocked"}', " "):
        error, _, _ = await failure(lambda r, n: httpx.Response(403, text=body))
        assert error.code == "inventory_refused_unknown", body


async def test_rate_limit_stops_all_requests_and_backs_off():
    service, calls, clock = make(lambda r, n: httpx.Response(429))
    with pytest.raises(InventoryError) as error:
        await service.get(ALICE)
    assert (error.value.code, error.value.retry_after) == ("steam_rate_limited", RATE_LIMIT_COOLDOWN)
    with pytest.raises(InventoryError):
        await service.get(BOB)
    assert len(calls) == 1
    clock.now += RATE_LIMIT_COOLDOWN + 1
    with pytest.raises(InventoryError) as error:
        await service.get(BOB)
    assert error.value.retry_after == RATE_LIMIT_COOLDOWN * 2


@pytest.mark.parametrize(
    "header,expected",
    [("600", 600), ("5", 120), ("nan", 120), ("-4", 120), ("junk", 120), ("999999", 1800)],
)
async def test_retry_after_header(header, expected):
    error, _, _ = await failure(lambda r, n: httpx.Response(429, headers={"Retry-After": header}))
    assert error.retry_after == expected


@pytest.mark.parametrize(
    "problem,code",
    [
        (httpx.ReadTimeout("slow"), "steam_timeout"),
        (httpx.ConnectError("down"), "steam_unavailable"),
        (httpx.Response(500), "steam_unavailable"),
    ],
)
async def test_transient_failures_are_retried_with_backoff(problem, code):
    error, calls, clock = await failure(lambda r, n: problem)
    assert (error.code, len(calls)) == (code, 3)
    assert 0.5 <= clock.slept[0] <= 1 and 1 <= clock.slept[1] <= 2


async def test_retry_recovers_with_a_smaller_page():
    service, calls, _ = make(lambda r, n: httpx.Response(500) if n == 1 else one_item(r, n))
    assert (await service.get(ALICE)).status == "complete"
    assert [c.url.params["count"] for c in calls] == ["2000", "1000"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=None),
        httpx.Response(200, json={"success": 1}),
        httpx.Response(200, json={"success": False, "total_inventory_count": 0}),
        httpx.Response(200, json={"success": 1, "assets": {}}),
        httpx.Response(302, headers={"Location": "https://example.test"}),
    ],
)
async def test_invalid_response_is_never_an_empty_inventory(response):
    error, _, _ = await failure(lambda r, n: response)
    assert error.code == "steam_invalid_response"


async def test_malformed_records_do_not_break_the_rest():
    def handler(request, count):
        return page(
            [asset(10, 1), "x", {"assetid": None}],
            [AK, None, {**AK, "classid": "4", "tags": "no", "descriptions": [1]}],
            asset_properties=[None, {"assetid": "10", "asset_properties": [None]}],
        )

    service, _, _ = make(handler)
    result = await service.get(ALICE)
    assert [item.assetId for item in result.items] == ["10"]
    assert result.status == "partial"


async def test_time_budget_ends_the_retrieval():
    service, calls, clock = make(None)

    def slow(request):
        calls.append(request)
        clock.now += 30
        return page([asset(len(calls), 1)], [AK], cursor=len(calls), total=99)

    service.client.transport = httpx.MockTransport(slow)
    result = await service.get(ALICE)
    assert (len(calls), result.partialReason) == (2, "steam_timeout")


# --- Normalization ----------------------------------------------------------


@pytest.mark.parametrize(
    "internal,label,name,expected",
    [
        ("CSGO_Type_Pistol", "Pistol", "Glock-18 | Fade", "weapon"),
        ("CSGO_Type_Knife", "Knife", "★ Karambit", "knife"),
        ("Type_Hands", "Gloves", "★ Driver Gloves", "glove"),
        ("Type_CustomPlayer", "Agent", "Ava", "agent"),
        ("CSGO_Tool_Sticker", "Sticker", "Sticker | Crown", "sticker"),
        ("CSGO_Type_WeaponCase", "Container", "Fracture Case", "case"),
        ("CSGO_Type_WeaponCase", "Container", "Paris 2023 Legends Sticker Capsule", "capsule"),
        ("CSGO_Tool_WeaponCase_KeyTag", "Key", "Fracture Case Key", "key"),
        ("CSGO_Type_MusicKit", "Music Kit", "Music Kit | Hades", "music_kit"),
        ("CSGO_Type_Spray", "Graffiti", "Sealed Graffiti | X", "graffiti"),
        ("CSGO_Tool_Keychain", "Charm", "Charm | Baby", "charm"),
        ("CSGO_Tool_Patch", "Patch", "Patch | Crown", "patch"),
        ("CSGO_Type_Collectible", "Collectible", "2020 Service Medal", "collectible"),
        ("CSGO_Type_Tool", "Tool", "Storage Unit", "tool"),
        ("CSGO_Type_Ticket", "Pass", "Viewer Pass", "pass"),
        ("Renamed_By_Valve", "Agent", "Ava", "agent"),
        ("Brand_New_Type", "Hologram", "Hologram | One", "other"),
    ],
)
async def test_categories(internal, label, name, expected):
    entry = description(1, name, (internal, label))
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [entry]))
    result = await service.get(ALICE)
    assert result.items[0].category == expected
    assert result.summary.categories[expected].assets == 1


async def test_type_text_is_the_last_resort():
    entry = {**description(1, "X", RIFLE), "tags": [], "type": "High Grade Music Kit"}
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [entry]))
    item = (await service.get(ALICE)).items[0]
    assert item.category == "music_kit"
    # Unknown, not "no".
    assert item.statTrak is None and item.souvenir is None


@pytest.mark.parametrize(
    "quality,stattrak,souvenir",
    [
        ("strange", True, False),
        ("unusual_strange", True, False),
        ("unusual", False, False),
        ("tournament", False, True),
    ],
)
async def test_stattrak_and_souvenir(quality, stattrak, souvenir):
    entry = {**AK, "tags": [tag("Type", *RIFLE), tag("Quality", quality, "Q")]}
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [entry]))
    item = (await service.get(ALICE)).items[0]
    assert (item.statTrak, item.souvenir) == (stattrak, souvenir)


async def test_quantity_and_unique_assets_are_separate():
    service, _, _ = make(lambda r, n: page([asset(10, 1, "7"), asset(9, 1), asset(8, 1, "x")], [AK]))
    summary = (await service.get(ALICE)).summary
    assert (summary.uniqueAssets, summary.totalQuantity) == (3, 9)


async def test_absent_values_are_null():
    bare = {"classid": "1", "instanceid": "0", "name": "Thing"}
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [bare]))
    item = (await service.get(ALICE)).items[0]
    for name in (
        "marketHashName itemType weaponType imageUrl imageUrlLarge rarity rarityColor rarityRank "
        "exterior statTrak souvenir tradable marketable wearRating patternTemplate inspectLink marketUrl"
    ).split():
        assert getattr(item, name) is None, name


@pytest.mark.parametrize(
    "link,expected",
    [
        (
            "steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S%owner_steamid%A%assetid%D99",
            f"steam://rungame/730/76561202255233023/+csgo_econ_action_preview%20S{ALICE}A10D99",
        ),
        ("steam://run/730//+csgo_econ_action_preview%2020302038", "steam://run/730//+csgo_econ_action_preview%2020302038"),
        ("steam://run/730//+csgo_econ_action_preview%20%propid:6%", None),
        ("steam://run/730//+csgo_econ_action_preview%20AB;+quit", None),
        ("steam://run/440//+csgo_econ_action_preview%20AB", None),
        ("javascript:csgo_econ_action_preview", None),
        ("https://evil.test/csgo_econ_action_preview", None),
    ],
)
async def test_inspect_links_are_complete_and_safe(link, expected):
    entry = {**AK, "actions": [{"link": link, "name": "Inspect"}]}
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [entry]))
    assert (await service.get(ALICE)).items[0].inspectLink == expected


@pytest.mark.parametrize("token", ["../../x", "https://evil.test/a.png", 'a" onerror="x', 5, ""])
async def test_image_tokens_are_validated(token):
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [{**AK, "icon_url": token}]))
    assert (await service.get(ALICE)).items[0].imageUrl is None


async def test_unmarketable_items_have_no_market_link():
    service, _, _ = make(lambda r, n: page([asset(10, 1)], [{**AK, "marketable": 0}]))
    assert (await service.get(ALICE)).items[0].marketUrl is None


def test_plain_text():
    assert plain_text("<div><img src=x onerror=y><br>Sticker: A</div>") == "Sticker: A"
    assert plain_text("one\n\ntwo &lt;b&gt;") == "one\n\ntwo <b>"
    assert plain_text(" ") is None and plain_text(None) is None


# --- Cache, refresh and concurrency -----------------------------------------


async def test_cache_refresh_cooldown_and_staleness():
    service, calls, clock = make(one_item)
    await service.get(ALICE)
    clock.now += 30
    cached = await service.get(ALICE)
    assert len(calls) == 1 and not cached.stale and cached.refreshAvailableIn == 30
    with pytest.raises(InventoryError) as error:
        await service.refresh(ALICE)
    assert (error.value.code, error.value.retry_after) == ("refresh_cooldown", 30)
    clock.now += 900
    # Old data is returned at once; only a refresh asks Steam.
    assert (await service.get(ALICE)).stale and len(calls) == 1
    assert not (await service.refresh(ALICE)).stale and len(calls) == 2
    clock.now += 25 * 3600
    await service.get(ALICE)
    assert len(calls) == 3


async def test_failed_refresh_returns_old_data_with_the_reason():
    service, calls, clock = make(lambda r, n: one_item(r, n) if n == 1 else httpx.Response(429))
    before = await service.get(ALICE)
    clock.now += 100
    after = await service.refresh(ALICE)
    assert after.items == before.items and after.syncedAt == before.syncedAt
    assert after.stale and after.lastError.code == "steam_rate_limited"
    assert after.refreshAvailableIn == RATE_LIMIT_COOLDOWN
    await service.refresh(ALICE)
    assert len(calls) == 2


async def test_partial_refresh_does_not_replace_complete_data():
    def handler(request, count):
        if count == 1:
            return page([asset(10, 1), asset(9, 1)], [AK])
        return page([asset(10, 1)], [AK], cursor=9, total=2) if count == 2 else httpx.Response(429)

    service, _, clock = make(handler)
    await service.get(ALICE)
    clock.now += 100
    result = await service.refresh(ALICE)
    assert len(result.items) == 2 and result.status == "complete"
    assert result.stale and result.lastError.code == "inventory_incomplete"


async def test_repeated_failures_do_not_flood_steam():
    service, calls, clock = make(lambda r, n: httpx.Response(403, text="null"))
    for read in (service.get, service.get, service.refresh):
        with pytest.raises(InventoryError):
            await read(ALICE)
    assert len(calls) == 1
    clock.now += 16
    with pytest.raises(InventoryError):
        await service.get(ALICE)
    assert len(calls) == 2


async def test_concurrent_reads_share_one_request_and_survive_a_disconnect():
    service, calls, _ = make(one_item)
    first = asyncio.create_task(service.get(ALICE))
    rest = [asyncio.create_task(read(ALICE)) for read in (service.get, service.refresh)]
    await asyncio.sleep(0)
    first.cancel()
    results = await asyncio.gather(*rest)
    assert len(calls) == 1 and all(len(r.items) == 1 for r in results)
    assert not service._inflight


async def test_accounts_never_share_data():
    def handler(request, count):
        owner = request.url.path.split("/")[2]
        return page([asset(1 if owner == ALICE else 2, 1)], [AK])

    service, calls, _ = make(handler)
    alice, bob = await asyncio.gather(service.get(ALICE), service.get(BOB))
    assert len(calls) == 2
    assert (alice.steamId, alice.items[0].assetId) == (ALICE, "1")
    assert (bob.steamId, bob.items[0].assetId) == (BOB, "2")


async def test_logs_hold_no_account_or_item_data(caplog):
    with caplog.at_level(logging.DEBUG, logger="cs2.steam.inventory"):
        service, _, _ = make(one_item)
        await service.get(ALICE)
        failing, _, _ = make(lambda r, n: httpx.Response(403, text="null"))
        with pytest.raises(InventoryError):
            await failing.get(BOB)
    assert "assets=1" in caplog.text and "code=inventory_private" in caplog.text
    assert ALICE not in caplog.text and BOB not in caplog.text and "Redline" not in caplog.text


def test_thousands_of_items_stay_cheap():
    from app.services.steam.inventory_client import RawInventory

    raw = RawInventory(
        assets={str(n): asset(n, 1) for n in range(1, 5001)}, descriptions={("1", "0"): AK}
    )
    started = datetime.now()
    assert summarize(build_items(ALICE, raw)).uniqueAssets == 5000
    assert datetime.now() - started < timedelta(seconds=5)


# --- HTTP endpoints ---------------------------------------------------------


@pytest.fixture
def api(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'inventory.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        for name, steam_id in (("alice", ALICE), ("bob", BOB)):
            user = User(steam_id=steam_id, nickname=name)
            db.add(user)
            db.flush()
            db.add(
                Session(
                    token_hash=digest(name),
                    user_id=user.id,
                    csrf=f"csrf-{name}",
                    expires=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            )
        db.commit()

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    buckets.clear()

    def start(handler):
        service, calls, clock = make(handler)
        monkeypatch.setattr(inventory, "service", service)
        return calls, clock

    with TestClient(app) as client:
        client.start, client.factory = start, factory
        yield client
    app.dependency_overrides.clear()
    engine.dispose()


def test_endpoint_uses_only_the_session_account(api):
    calls, _ = api.start(one_item)
    assert api.get("/v1/me/inventory").status_code == 401 and not calls
    api.cookies.set("cs2_session", "alice")
    response = api.get(f"/v1/me/inventory?steamId={BOB}&steam_id={BOB}")
    assert response.json()["steamId"] == ALICE
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-encoding"] == "gzip"
    assert BOB not in str(calls[0].url)
    api.cookies.set("cs2_session", "bob")
    assert api.get("/v1/me/inventory").json()["steamId"] == BOB
    plain = api.get("/v1/me/inventory", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json()["steamId"] == BOB


def test_refresh_needs_csrf_and_reports_the_cooldown(api):
    calls, _ = api.start(one_item)
    api.cookies.set("cs2_session", "alice")
    path = "/v1/me/inventory/refresh"
    assert api.post(path).status_code == 403
    assert api.post(path, headers={"x-csrf-token": "csrf-bob"}).status_code == 403
    assert not calls
    headers = {"x-csrf-token": "csrf-alice"}
    assert api.post(path, headers=headers).status_code == 200
    limited = api.post(path, headers=headers)
    assert limited.status_code == 429 and len(calls) == 1
    assert limited.json()["code"] == "refresh_cooldown"
    assert limited.headers["retry-after"] == str(limited.json()["retryAfter"])


@pytest.mark.parametrize(
    "response,status,code",
    [
        (httpx.Response(403, text="null"), 409, "inventory_private"),
        (httpx.Response(429), 503, "steam_rate_limited"),
        (httpx.Response(200, text="?"), 502, "steam_invalid_response"),
    ],
)
def test_structured_errors(api, response, status, code):
    api.start(lambda r, n: response)
    api.cookies.set("cs2_session", "alice")
    result = api.get("/v1/me/inventory")
    assert result.status_code == status
    assert set(result.json()) == {"detail", "code", "retryAfter"} and result.json()["code"] == code


def test_session_revoked_while_steam_answers_gets_nothing(api):
    def handler(request, count):
        with api.factory() as db:
            db.delete(db.get(Session, digest("alice")))
            db.commit()
        return one_item(request, count)

    api.start(handler)
    api.cookies.set("cs2_session", "alice")
    response = api.get("/v1/me/inventory")
    assert response.status_code == 401 and "items" not in json.loads(response.text)


# --- Phase 02 hardening: fail-closed provider gate and resource bounds -------

async def test_provider_disabled_by_default(monkeypatch):
    """While the provider is not authorized, no request leaves the process."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", False, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", False, raising=False)
    service, calls, _ = make(one_item)
    with pytest.raises(InventoryError) as error:
        await service.get(ALICE)
    assert error.value.code == "provider_disabled" and calls == []
    assert service._entries == {} and service._failures == {}


async def test_enabled_without_authorization_stays_closed(monkeypatch):
    """Flipping only the enabled flag is not enough: authorization is its own
    explicit decision, and a private deployment grants it by itself never."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", True, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", False, raising=False)
    service, calls, _ = make(one_item)
    with pytest.raises(InventoryError) as error:
        await service.get(ALICE)
    assert error.value.code == "provider_disabled" and calls == []


async def test_multi_worker_deployment_stays_closed(monkeypatch):
    """Cache and cooldown are process-local, so N workers multiply upstream
    traffic while each keeps a private cooldown. The provider refuses to
    activate on a declared multi-worker deployment."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_workers", 2, raising=False)
    service, calls, _ = make(one_item)
    with pytest.raises(InventoryError) as error:
        await service.get(ALICE)
    assert error.value.code == "provider_disabled" and calls == []


async def test_reader_itself_refuses_when_not_authorized(monkeypatch):
    """The gate is in the reader too, not only in the service front end."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", False, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", False, raising=False)
    clock = Clock()
    client = SteamInventoryClient(httpx.MockTransport(one_item), clock, clock.sleep)
    with pytest.raises(InventoryError) as error:
        await client.fetch(ALICE)
    assert error.value.code == "provider_disabled"


def test_endpoint_reports_provider_disabled(api, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", False, raising=False)
    calls, _ = api.start(one_item)
    api.cookies.set("cs2_session", "alice")
    response = api.get("/v1/me/inventory")
    assert response.status_code == 503 and calls == []
    body = response.json()
    assert body["code"] == "provider_disabled" and set(body) == {"detail", "code", "retryAfter"}
    refresh = api.post("/v1/me/inventory/refresh", headers={"x-csrf-token": "csrf-alice"})
    assert refresh.status_code == 503 and refresh.json()["code"] == "provider_disabled"


def test_capabilities_report_provider_state(api, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", False, raising=False)
    assert api.get("/v1/capabilities").json()["inventory"] == "disabled"
    monkeypatch.setattr(settings, "steam_inventory_provider_enabled", True, raising=False)
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", False, raising=False)
    assert api.get("/v1/capabilities").json()["inventory"] == "unauthorized"
    monkeypatch.setattr(settings, "steam_inventory_provider_authorized", True, raising=False)
    assert api.get("/v1/capabilities").json()["inventory"] == "active"
    monkeypatch.setattr(settings, "steam_inventory_max_workers", 4, raising=False)
    assert api.get("/v1/capabilities").json()["inventory"] == "multi-worker"


async def test_item_cap_truncates_a_huge_account(monkeypatch):
    """Retrieval stops at the configured cap and says so precisely."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_items", 5000, raising=False)

    def handler(request, n):
        base = (n - 1) * 2000
        return page(
            [asset(base + i, 1) for i in range(1, 2001)],
            [description(1, "AK-47 | Redline", RIFLE)],
            cursor=n * 2000,
            total=9999,
        )

    service, calls, _ = make(handler)
    response = await service.get(ALICE)
    assert (response.status, response.partialReason, response.truncated) == (
        "partial",
        "item_limit",
        True,
    )
    assert response.summary.uniqueAssets == 5000
    assert response.reportedCount == 9999
    assert response.hiddenCount == 0  # partial: no complete list to diff
    assert len(calls) == 3


async def test_small_account_is_not_marked_truncated(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_items", 5000, raising=False)
    service, _, _ = make(one_item)
    response = await service.get(ALICE)
    assert (response.status, response.truncated) == ("complete", False)


async def test_page_limit_stays_a_truncation_not_a_failure():
    """Hitting the reader's own page cap is a deliberate cap of this server."""
    service, _, _ = make(lambda r, n: page([asset(n, 1)], [AK], cursor=n, total=999999))
    response = await service.get(ALICE)
    assert (response.partialReason, response.truncated) == ("page_limit", True)


async def test_cache_item_budget_evicts_the_oldest_account(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_cache_max_items", 3, raising=False)
    service, _, _ = make(one_item)
    for sid in (ALICE, BOB, "76561198000000002", "76561198000000003"):
        await service.get(sid)
    assert ALICE not in service._entries  # least recently used, evicted first
    assert len(service._entries) == 3 and service._cached_items == 3


async def test_cache_byte_budget_evicts_the_oldest_account(monkeypatch):
    from app.core.config import settings

    service, _, _ = make(one_item)
    await service.get(ALICE)
    size = service._entries[ALICE].byte_size
    assert size > 0
    monkeypatch.setattr(settings, "steam_inventory_cache_max_bytes", 2 * size - 1, raising=False)
    await service.get(BOB)
    assert ALICE not in service._entries and BOB in service._entries
    assert service._cached_bytes <= 2 * size - 1


async def test_newest_entry_survives_a_tight_budget(monkeypatch):
    """Eviction keeps the account the user is looking at."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_cache_max_items", 1, raising=False)
    service, _, _ = make(one_item)
    await service.get(ALICE)
    await service.get(BOB)
    assert BOB in service._entries


async def test_daily_request_budget_stops_all_accounts(monkeypatch):
    """A provider-wide ceiling shared by every account in the process."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_daily_request_budget", 2, raising=False)

    def handler(request, n):
        if n == 1:
            return page([asset(1, 1)], [AK], cursor=1)
        return page([asset(2, 1)], [AK])

    service, calls, _ = make(handler)
    first = await service.get(ALICE)
    assert len(calls) == 2
    with pytest.raises(InventoryError) as error:
        await service.get(BOB)
    assert error.value.code == "daily_budget_exhausted"
    assert error.value.retry_after and error.value.retry_after >= 1
    assert len(calls) == 2  # not a single extra request left the process
    assert first.stale is False


async def test_daily_request_budget_resets_the_next_day(monkeypatch):
    from app.core.config import settings

    day = [datetime(2026, 1, 1, 23, 59, 0, tzinfo=timezone.utc)]

    def date_fn():
        return day[0]

    monkeypatch.setattr(settings, "steam_inventory_daily_request_budget", 2, raising=False)

    def handler(request, n):
        if n == 1:
            return page([asset(1, 1)], [AK], cursor=1)
        return page([asset(2, 1)], [AK])

    service, calls, clock = make(handler, date_fn=date_fn)
    await service.get(ALICE)
    with pytest.raises(InventoryError):
        await service.get(BOB)
    clock.now += 30  # the recorded failure ages out
    day[0] += timedelta(minutes=2)  # UTC midnight passes
    await service.get(BOB)
    assert len(calls) == 3 and service.client.requests_today() == 1


async def test_account_fetches_are_paced_provider_wide(monkeypatch):
    """At least the configured interval between two upstream fetch starts."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_min_fetch_interval", 5.0, raising=False)
    service, calls, clock = make(one_item)
    await service.get(ALICE)
    await service.get(BOB)
    assert 5.0 in clock.slept and len(calls) == 2


async def test_no_pacing_is_configurable(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_min_fetch_interval", 0.0, raising=False)
    service, _, clock = make(one_item)
    await service.get(ALICE)
    await service.get(BOB)
    assert clock.slept == [] or 2.0 not in clock.slept


async def test_upstream_concurrency_is_bounded(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_upstream_concurrency", 1, raising=False)
    clock = Clock()
    client = SteamInventoryClient(httpx.MockTransport(one_item), clock, clock.sleep)
    assert client._slots()._value == 1


async def test_oversized_first_page_is_rejected(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_page_bytes", 2048, raising=False)
    body = json.dumps(
        {"success": 1, "assets": [], "descriptions": [], "total_inventory_count": 0}
    ).encode() + b" " * 4096
    error, _, _ = await failure(lambda r, n: httpx.Response(200, content=body))
    assert error.code == "steam_payload_too_large"


async def test_oversized_later_page_keeps_the_first_pages(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "steam_inventory_max_page_bytes", 2048, raising=False)

    def handler(request, n):
        if n == 1:
            return page([asset(1, 1)], [AK], cursor=1)
        body = json.dumps(
            {"success": 1, "assets": [], "descriptions": [], "total_inventory_count": 9}
        ).encode() + b" " * 4096
        return httpx.Response(200, content=body)

    service, calls, _ = make(handler)
    response = await service.get(ALICE)
    assert (response.status, response.partialReason) == ("partial", "steam_payload_too_large")
    assert response.summary.uniqueAssets == 1
    assert response.lastError is None


async def test_older_retrieval_does_not_drop_a_newer_inflight_entry():
    """F-7: a finished task must only remove its own in-flight entry."""
    started = threading.Event()
    release = threading.Event()

    def slow(request, n):
        started.set()
        release.wait(5)
        return one_item(request, n)

    service, _, _ = make(slow)
    loop = asyncio.get_running_loop()
    first = loop.create_task(service._load(ALICE))
    while not started.is_set():
        await asyncio.sleep(0)
    sentinel = loop.create_task(asyncio.sleep(3600))
    service._inflight[ALICE] = sentinel
    release.set()
    await first
    assert service._inflight.get(ALICE) is sentinel
    sentinel.cancel()


def test_large_inventory_memory_and_response_size():
    """The F-2 data point for a capped account, recorded as a regression test.

    A full 5,000-item entry (the default cap) is measured: serialized cache
    size and HTTP response size, raw and gzipped, must stay inside the
    configured budgets. The audit measured ≈7.9 KB of objects and a 5.61 MB
    JSON response for 5,000 items.
    """
    from app.core.config import settings
    from app.services.steam.inventory_client import RawInventory

    monkey_free_items = 5000
    raw = RawInventory(
        assets={str(n): asset(n, 1) for n in range(1, monkey_free_items + 1)},
        descriptions={("1", "0"): AK},
    )
    items = build_items(ALICE, raw)
    entry = Entry(
        items=items,
        summary=summarize(items),
        reported_count=monkey_free_items,
        partial_reason=None,
        stored_at=1000.0,
        synced_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        byte_size=estimate_entry_size(items),
    )
    service = InventoryService(client=None, clock=lambda: 1000.0)
    service._store(ALICE, entry)
    assert service._cached_items == monkey_free_items
    assert service._cached_bytes == entry.byte_size
    # One capped account must fit the default process-wide byte budget on
    # its own, with room for other accounts.
    assert entry.byte_size < settings.steam_inventory_cache_max_bytes / 2
    response = service._response(ALICE, entry)
    body = response.model_dump_json().encode()
    assert len(body) < settings.steam_inventory_cache_max_bytes  # raw response bound
    assert len(gzip.compress(body, 5)) < 1_000_000  # what a phone actually downloads
