"""Contract fixtures only: no real CS2Cap, Steam or artwork requests."""
import asyncio
import json

import pytest

from app.api.market import market_access
from app.core.config import settings
from app.models.database import User
from app.services.pricing.errors import MarketError
from app.services.pricing.providers.cs2cap import CS2CapProvider, safe_artwork_url
from app.services.pricing.service import PricingService
from test_market_pricing_http import StreamingTransport

KEY = "AK-47 | Redline (Field-Tested)"
DOPPLER = "★ Karambit | Doppler (Factory New)"
OWNER = "76561198000000000"


def row(name=KEY, **kwargs):
    return {
        "provider": "steam", "item_id": 7, "market_hash_name": name,
        "phase": None, "lowest_ask": 1234, "quantity": 3,
        "last_updated": "2026-12-29T12:00:00Z", "stale": False, **kwargs,
    }


def make_provider(responder, artwork=True, **kwargs):
    def handle(request):
        assert request.headers["authorization"] == "Bearer fixture-key"
        assert request.url.host == "api.cs2c.app"
        status, payload = responder(request)
        return status, {}, json.dumps(payload).encode()
    return CS2CapProvider(api_key="fixture-key", artwork_authorized=artwork,
                          timeout_seconds=5, transport=StreamingTransport(handle), **kwargs)


def test_exact_quote_and_image_and_bounded_requests():
    seen = []
    def responder(request):
        seen.append(request.url.path)
        if request.url.path.endswith("/prices"):
            assert request.url.params["providers"] == "steam"
            assert request.url.params["currency"] == "EUR"
            return 200, {"meta": {"currency": "EUR"}, "pagination": {"total": 2},
                         "items": [row(), row(DOPPLER, item_id=8)]}
        return 200, {"items": [{"item_id": 7, "market_hash_name": KEY, "phase": None,
                               "item_type": "Weapon", "base_name": "AK-47",
                               "image_url": "https://cdn.cs2c.app/images/example.png",
                               "rarity_color": "d32ce6"}]}
    snapshot = asyncio.run(make_provider(responder).fetch_catalog())
    assert seen == ["/v1/prices", "/v1/items"]
    point = snapshot.items[KEY]
    assert point.listingMinMinor == 1234 and point.quantity == 3
    assert point.imageUrl == "https://cdn.cs2c.app/images/example.png"
    assert point.rarityColor == "#d32ce6"
    assert point.marketPage.startswith("https://steamcommunity.com/market/listings/730/")
    assert snapshot.items[DOPPLER].variantAmbiguous
    assert snapshot.items[DOPPLER].listingMinMinor is None
    assert snapshot.items[DOPPLER].imageUrl is None


def test_preview_stops_after_three_pages_and_no_artwork_request():
    seen = []
    def responder(request):
        seen.append(int(request.url.params["offset"]))
        return 200, {"meta": {"currency": "EUR"}, "items": [row()]}
    snapshot = asyncio.run(make_provider(responder, artwork=False).fetch_catalog())
    assert seen == [0, 100, 200]
    assert snapshot.items[KEY].imageUrl is None


@pytest.mark.parametrize("bad", [
    "https://cdn.cs2c.app.evil.test/images/x.png", "http://cdn.cs2c.app/images/x",
    "https://cdn.cs2c.app/other/x", "https://cdn.cs2c.app:444/images/x",
    "https://cdn.cs2c.app/images/x?foo=bar", "/images/x",
])
def test_artwork_allowlist(bad):
    assert safe_artwork_url(bad) is None


def test_wrong_currency_rejected():
    with pytest.raises(MarketError, match="invalid response"):
        asyncio.run(make_provider(lambda _: (200, {"meta": {"currency": "USD"}, "items": [row()]})).fetch_catalog())


def test_429_stops_all_remaining_requests():
    seen = []
    def responder(request):
        seen.append(request.url.path)
        return 429, {}
    with pytest.raises(MarketError) as err:
        asyncio.run(make_provider(responder).fetch_catalog())
    assert err.value.code == "provider_rate_limited"
    assert len(seen) == 1


def test_recheck_before_each_request():
    count = 0
    async def pre_send():
        nonlocal count
        count += 1
        if count == 2:
            raise MarketError("provider_disabled", "revoked")
    with pytest.raises(MarketError, match="revoked"):
        asyncio.run(make_provider(lambda _: (200, {"meta": {"currency": "EUR"}, "items": [row()]}),
                                  before_send=pre_send).fetch_catalog())
    assert count == 2


def test_personal_owner_gate_and_pacing(monkeypatch):
    for k, v in {
        "market_pricing_provider": "cs2cap", "market_pricing_provider_enabled": True,
        "market_pricing_provider_authorized": True, "cs2cap_private_preview": True,
        "cs2cap_api_key": "fixture-key", "cs2cap_preview_steam_id": OWNER,
        "market_pricing_catalog_refresh_seconds": 330,
    }.items():
        monkeypatch.setattr(settings, k, v)
    assert settings.market_pricing_provider_state() == "active"
    service = PricingService()
    assert service.catalog_refresh_seconds == 14400
    with pytest.raises(MarketError) as exc:
        market_access(User(steam_id="76561198000000001"))
    assert exc.value.code == "provider_unauthorized"
    assert asyncio.run(service.get_sales_history(KEY)).status == "unavailable"
    monkeypatch.setattr(settings, "cs2cap_api_key", "")
    assert settings.market_pricing_provider_state() == "misconfigured"
