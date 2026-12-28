"""Phase 03.1 unit tests for CS2 Companion Market Data & Pricing Engine.

All tests use deterministic fixtures only — zero live upstream requests.
"""

import asyncio
from datetime import datetime, timezone

import pytest

from app.core.config import settings
from app.services.pricing.cache import SnapshotCache
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import (
    is_doppler_family,
    make_skin_key,
    parse_skin_identity,
    split_skin_key,
)
from app.services.pricing.limiter import MemoryMarketLimiter
from app.services.pricing.money import format_minor_units, normalize_currency, to_minor_units
from app.services.pricing.providers.base import CatalogSnapshot
from app.services.pricing.providers.skinport import (
    parse_skinport_items_payload,
    parse_skinport_sales_payload,
)
from app.services.pricing.service import PricingService


class TestMoneyPrecision:
    def test_decimal_string_and_numeric_parsing(self):
        assert to_minor_units("26.01", "EUR") == 2601
        assert to_minor_units("0.10", "EUR") == 10
        assert to_minor_units("0.20", "EUR") == 20
        assert to_minor_units(22, "EUR") == 2200
        assert to_minor_units(2310.87, "EUR") == 231087
        assert to_minor_units("19.995", "EUR") == 2000

    def test_missing_or_invalid_values_stay_none(self):
        for bad in (None, "", "   ", True, False, -5, "-1.00", "NaN", "Infinity", "abc"):
            assert to_minor_units(bad, "EUR") is None

    def test_format_minor_units(self):
        assert format_minor_units(2601, "EUR") == "26.01"
        assert format_minor_units(0, "EUR") == "0.00"
        assert format_minor_units(None, "EUR") is None

    def test_currency_normalization(self):
        assert normalize_currency("usd") == "USD"
        assert normalize_currency("XYZ", default="EUR") == "EUR"


class TestSkinIdentity:
    def test_composite_key_and_doppler_variants(self):
        bp = parse_skin_identity("★ Talon Knife | Doppler (Minimal Wear)", "Black Pearl")
        p2 = parse_skin_identity("★ Talon Knife | Doppler (Minimal Wear)", "Phase 2")
        assert bp.skin_key == "★ Talon Knife | Doppler (Minimal Wear)::black-pearl"
        assert p2.skin_key == "★ Talon Knife | Doppler (Minimal Wear)::phase-2"
        assert bp.skin_key != p2.skin_key
        assert is_doppler_family(bp.market_hash_name)
        assert split_skin_key(bp.skin_key) == (
            "★ Talon Knife | Doppler (Minimal Wear)",
            "black-pearl",
        )

    def test_stattrak_souvenir_and_exterior(self):
        st = parse_skin_identity("StatTrak™ AK-47 | Redline (Field-Tested)")
        assert st.is_stattrak is True
        assert st.is_souvenir is False
        assert st.exterior == "Field-Tested"
        assert st.weapon == "AK-47"

        sv = parse_skin_identity("Souvenir AWP | Dragon Lore (Factory New)")
        assert sv.is_souvenir is True
        assert sv.is_stattrak is False
        assert sv.exterior == "Factory New"

    def test_missing_attributes_are_not_inferred(self):
        case = parse_skin_identity("Glove Case")
        assert case.variant is None
        assert case.exterior is None
        assert case.weapon is None
        assert make_skin_key("Glove Case") == "Glove Case"


class TestSkinportParsers:
    def test_parse_items_preserves_variants_and_null_prices(self):
        now = datetime.now(timezone.utc).isoformat()
        payload = [
            {
                "market_hash_name": "AK-47 | Aquamarine Revenge (Battle-Scarred)",
                "version": None,
                "currency": "EUR",
                "suggested_price": 26.01,
                "min_price": 22,
                "max_price": 55.18,
                "mean_price": 34.93,
                "median_price": 34.62,
                "quantity": 15,
                "updated_at": 1793785214,
            },
            {
                "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
                "version": "Black Pearl",
                "currency": "EUR",
                "suggested_price": 2310.87,
                "min_price": None,
                "max_price": None,
                "mean_price": None,
                "median_price": None,
                "quantity": 0,
                "updated_at": 1793785214,
            },
        ]
        items = parse_skinport_items_payload(payload, "EUR", now)
        assert len(items) == 2
        ak = items["AK-47 | Aquamarine Revenge (Battle-Scarred)"]
        assert ak.listingMinMinor == 2200
        assert ak.suggestedPriceMinor == 2601
        assert ak.quantity == 15

        bp = items["★ Talon Knife | Doppler (Minimal Wear)::black-pearl"]
        assert bp.listingMinMinor is None
        assert bp.suggestedPriceMinor == 231087
        assert bp.quantity == 0

    def test_parse_sales_marks_aggregated_only(self):
        now = datetime.now(timezone.utc).isoformat()
        payload = [
            {
                "market_hash_name": "Glove Case",
                "version": None,
                "last_24_hours": {"min": 5, "max": 6.38, "avg": 5.9, "median": 5.96, "volume": 118},
                "last_7_days": {"min": 4.9, "max": 6.43, "avg": 5.83, "median": 5.8, "volume": 730},
                "last_30_days": None,
                "last_90_days": None,
            }
        ]
        sales = parse_skinport_sales_payload(payload, "EUR", now)
        item = sales["Glove Case"]
        assert item.isAggregatedOnly is True
        assert item.last24Hours is not None
        assert item.last24Hours.medianMinor == 596
        assert item.last24Hours.volume == 118
        assert item.last30Days is None

    def test_malformed_payload_rejected(self):
        with pytest.raises(MarketError) as exc:
            parse_skinport_items_payload({"not": "a list"}, "EUR", "2026-12-28T00:00:00+00:00")
        assert exc.value.code == "provider_invalid_response"


class TestLimiterAndCache:
    def test_pacing_quota_and_monotonic_cooldown(self):
        lim = MemoryMarketLimiter(max_per_window=2, window_seconds=300.0, min_refresh_interval=10.0)
        assert lim.reserve("skinport", now=100.0).allowed is True
        # Pacing blocks immediate retry
        r_pace = lim.reserve("skinport", now=105.0)
        assert r_pace.allowed is False and r_pace.reason == "pacing"
        assert lim.reserve("skinport", now=115.0).allowed is True
        # Quota blocks 3rd call in window
        r_quota = lim.reserve("skinport", now=130.0)
        assert r_quota.allowed is False and r_quota.reason == "quota"
        # Cooldown is never shortened
        d1 = lim.start_cooldown("skinport", 330.0, now=130.0)
        d2 = lim.start_cooldown("skinport", 60.0, now=140.0)
        assert d2 == d1
        assert lim.cooldown_remaining("skinport", now=140.0) >= 319

    def test_cache_single_flight_and_stale_fallback(self):
        async def _run():
            cache: SnapshotCache[str] = SnapshotCache(ttl_seconds=0.01)
            calls = 0

            async def _loader():
                nonlocal calls
                calls += 1
                await asyncio.sleep(0.02)
                return "v1"

            results = await asyncio.gather(
                cache.get_or_refresh("EUR", _loader),
                cache.get_or_refresh("EUR", _loader),
            )
            assert calls == 1
            assert results == [("v1", False), ("v1", False)]

            await asyncio.sleep(0.02)

            async def _fail():
                raise RuntimeError("boom")

            data, stale = await cache.get_or_refresh("EUR", _fail)
            assert data == "v1" and stale is True

        asyncio.run(_run())


class TestPricingService:
    def test_disabled_by_default(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        svc = PricingService()
        caps = svc.capabilities()
        assert caps.enabled is False
        assert caps.state == "disabled"
        with pytest.raises(MarketError) as exc:
            asyncio.run(svc.get_catalog(currency="EUR"))
        assert exc.value.code == "provider_disabled"

    def test_ambiguous_doppler_never_receives_generic_price(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)

        now = datetime.now(timezone.utc).isoformat()
        parsed = parse_skinport_items_payload(
            [
                {
                    "market_hash_name": "★ Karambit | Doppler (Factory New)",
                    "version": "Phase 2",
                    "min_price": 2500,
                    "suggested_price": 2600,
                    "quantity": 3,
                    "updated_at": 1793785214,
                }
            ],
            "EUR",
            now,
        )

        class _StubProvider:
            name = "skinport"

            async def fetch_catalog(self, currency="EUR"):
                return CatalogSnapshot(provider="skinport", currency=currency, fetched_at=now, items=parsed)

            async def fetch_sales_history(self, currency="EUR"):
                raise NotImplementedError

        svc = PricingService(provider=_StubProvider(), limiter=MemoryMarketLimiter(min_refresh_interval=0))
        point = asyncio.run(svc.get_item_price("★ Karambit | Doppler (Factory New)", currency="EUR"))
        assert point.status == "unavailable"
        assert point.variantAmbiguous is True
        assert point.listingMinMinor is None
