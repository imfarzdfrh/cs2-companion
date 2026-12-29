"""Phase 03.1.1 unit tests for the Market Data & Pricing Engine.

Deterministic fixtures only — zero live upstream requests. Each class maps to a
finding from the Phase 03.1.1 adversarial review; the regression tests are
marked with the defect they pin down.
"""

import asyncio
import time
from decimal import Decimal

import pytest

from app.core.config import settings
from app.services.pricing.cache import SnapshotCache
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import (
    InvalidSkinIdentity,
    is_doppler_family,
    is_valid_skin_key,
    make_skin_key,
    parse_skin_identity,
    split_skin_key,
)
from app.services.pricing.limiter import (
    DOCUMENTED_MAX_REQUESTS_PER_WINDOW,
    DOCUMENTED_WINDOW_SECONDS,
    MIN_COOLDOWN_SECONDS,
    MemoryMarketLimiter,
    cooldown_delay,
    effective_limits,
)
from app.services.pricing.money import (
    MAX_MINOR_UNITS,
    format_minor_units,
    normalize_currency,
    parse_currency,
    to_minor_units,
)
from app.services.pricing.providers.base import (
    build_catalog_snapshot,
    build_sales_snapshot,
)
from app.services.pricing.providers.skinport import (
    parse_skinport_items_payload,
    parse_skinport_sales_payload,
)
from app.services.pricing.service import PricingService

FETCHED_AT = "2026-12-28T00:00:00+00:00"

AK_ITEM = {
    "market_hash_name": "AK-47 | Aquamarine Revenge (Battle-Scarred)",
    "version": None,
    "currency": "EUR",
    "suggested_price": Decimal("26.01"),
    "min_price": Decimal("22"),
    "max_price": Decimal("55.18"),
    "mean_price": Decimal("34.93"),
    "median_price": Decimal("34.62"),
    "quantity": 15,
    "updated_at": 1793785214,
    "item_page": "https://skinport.com/item/ak-47-aquamarine-revenge",
    "market_page": "https://skinport.com/market/rifle/ak-47?item=Aquamarine%20Revenge",
}

DOPPLER_PHASE_2 = {
    "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
    "version": "Phase 2",
    "currency": "EUR",
    "suggested_price": Decimal("2310.87"),
    "min_price": None,
    "max_price": None,
    "mean_price": None,
    "median_price": None,
    "quantity": 0,
    "updated_at": 1793785214,
}

DOPPLER_BLACK_PEARL = {
    **DOPPLER_PHASE_2,
    "version": "Black Pearl",
    "suggested_price": Decimal("4000.00"),
}


# --------------------------------------------------------------------------
# Money precision and bounds
# --------------------------------------------------------------------------
class TestMoneyPrecision:
    def test_decimal_string_and_numeric_parsing(self):
        assert to_minor_units("26.01", "EUR") == 2601
        assert to_minor_units("0.10", "EUR") == 10
        assert to_minor_units("0.20", "EUR") == 20
        assert to_minor_units(22, "EUR") == 2200
        assert to_minor_units(Decimal("2310.87"), "EUR") == 231087
        # Binary floats are converted through their shortest decimal form.
        assert to_minor_units(0.1 + 0.2, "EUR") == 30
        assert to_minor_units(19.995, "EUR") == 2000

    def test_missing_or_invalid_values_stay_none(self):
        for bad in (None, "", "   ", True, False, -5, "-1.00", "NaN", "Infinity", "abc"):
            assert to_minor_units(bad, "EUR") is None

    def test_absurd_values_are_rejected_without_raising(self):
        """Regression: ``to_minor_units`` raised decimal.InvalidOperation.

        ``1e30`` / ``1e400`` used to escape as an unhandled exception (a 500)
        because the quantize ran before any bound check.
        """
        assert to_minor_units("1e30", "EUR") is None
        assert to_minor_units("1e400", "EUR") is None
        assert to_minor_units(Decimal("1e400"), "EUR") is None
        # Ceiling is 10^15 minor units = 10^13 major units.
        assert to_minor_units("10000000000000", "EUR") == 10**15
        assert to_minor_units("10000000000001", "EUR") is None
        assert to_minor_units(str(MAX_MINOR_UNITS), "EUR") is None

    def test_format_minor_units(self):
        assert format_minor_units(2601, "EUR") == "26.01"
        assert format_minor_units(0, "EUR") == "0.00"
        assert format_minor_units(None, "EUR") is None
        assert format_minor_units(MAX_MINOR_UNITS * 10, "EUR") is None

    def test_normalize_currency_is_lenient_but_parse_is_strict(self):
        assert normalize_currency("usd") == "USD"
        assert normalize_currency("XYZ") == "EUR"
        assert parse_currency("usd") == "USD"
        assert parse_currency(None, default="EUR") == "EUR"
        with pytest.raises(MarketError) as exc:
            parse_currency("XYZ")
        assert exc.value.code == "unsupported_currency"
        assert exc.value.status_code == 400

    def test_currency_allowlist_is_enforced(self):
        """A supported currency that the deployment did not enable is rejected."""
        with pytest.raises(MarketError) as exc:
            parse_currency("USD", allowed=frozenset({"EUR"}))
        assert exc.value.code == "unsupported_currency"


# --------------------------------------------------------------------------
# Skin identity
# --------------------------------------------------------------------------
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

    def test_malformed_versions_are_rejected_not_degraded(self):
        """Regression: an unusable ``version`` fell back to the generic key.

        That merged distinct variants into one identity, so a phase-specific
        item could answer a generic lookup (and vice versa).
        """
        for bad_version in ({"phase": 2}, 2, "", "   ", "Phase::2", "x" * 200, "bad\x00var"):
            with pytest.raises(InvalidSkinIdentity):
                parse_skin_identity("★ Karambit | Doppler (Factory New)", bad_version)

    def test_separator_cannot_be_smuggled_into_a_key(self):
        with pytest.raises(InvalidSkinIdentity):
            parse_skin_identity("Weird::Name")
        with pytest.raises(InvalidSkinIdentity):
            parse_skin_identity("x" * 400)
        with pytest.raises(InvalidSkinIdentity):
            parse_skin_identity("Name\x07with-control")

    def test_slug_collisions_are_explicit(self):
        # "Phase 2" and "Phase-2" are the same variant by design; "Black Pearl"
        # is not.
        first = make_skin_key("★ Karambit | Doppler (Factory New)", "Phase 2")
        second = make_skin_key("★ Karambit | Doppler (Factory New)", "Phase-2")
        third = make_skin_key("★ Karambit | Doppler (Factory New)", "Black Pearl")
        assert first == second
        assert first != third

    def test_client_key_validation(self):
        assert is_valid_skin_key("Glove Case")
        assert is_valid_skin_key("★ Talon Knife | Doppler (Minimal Wear)::black-pearl")
        for bad in ("", "   ", "Weird::Name", "Name::", "a" * 400, "Name\x00", None, 5):
            assert not is_valid_skin_key(bad)

    def test_doppler_family_detection(self):
        assert is_doppler_family("★ Karambit | Gamma Doppler (Factory New)")
        assert not is_doppler_family("AK-47 | Redline (Field-Tested)")


# --------------------------------------------------------------------------
# Provider payload parsing
# --------------------------------------------------------------------------
class TestSkinportParsers:
    def test_parse_items_preserves_variants_and_null_prices(self):
        items = parse_skinport_items_payload(
            [AK_ITEM, DOPPLER_PHASE_2], "EUR", FETCHED_AT
        )
        assert len(items) == 2
        ak = items["AK-47 | Aquamarine Revenge (Battle-Scarred)"]
        assert ak.listingMinMinor == 2200
        assert ak.suggestedPriceMinor == 2601
        assert ak.quantity == 15
        assert ak.currency == "EUR"
        assert ak.itemPage == AK_ITEM["item_page"]

        phase2 = items["★ Talon Knife | Doppler (Minimal Wear)::phase-2"]
        assert phase2.listingMinMinor is None
        assert phase2.suggestedPriceMinor == 231087
        assert phase2.quantity == 0
        assert phase2.variant == "Phase 2"

    def test_parse_sales_marks_aggregated_only(self):
        payload = [
            {
                "market_hash_name": "Glove Case",
                "version": None,
                "last_24_hours": {
                    "min": 5,
                    "max": Decimal("6.38"),
                    "avg": Decimal("5.9"),
                    "median": Decimal("5.96"),
                    "volume": 118,
                },
                "last_7_days": None,
                "last_30_days": None,
                "last_90_days": None,
            }
        ]
        sales = parse_skinport_sales_payload(payload, "EUR", FETCHED_AT)
        item = sales["Glove Case"]
        assert item.isAggregatedOnly is True
        assert item.last24Hours is not None
        assert item.last24Hours.medianMinor == 596
        assert item.last24Hours.volume == 118
        assert item.last7Days is None

    def test_malformed_payload_rejected(self):
        with pytest.raises(MarketError) as exc:
            parse_skinport_items_payload({"not": "a list"}, "EUR", FETCHED_AT)
        assert exc.value.code == "provider_invalid_response"

    def test_empty_payloads_are_rejected(self):
        """Regression: an empty payload replaced a valid snapshot."""
        for parser in (parse_skinport_items_payload, parse_skinport_sales_payload):
            with pytest.raises(MarketError) as exc:
                parser([], "EUR", FETCHED_AT)
            assert exc.value.code == "provider_empty_response"

    def test_conflicting_duplicate_entries_are_rejected(self):
        conflicting = {**AK_ITEM, "min_price": Decimal("99")}
        with pytest.raises(MarketError) as exc:
            parse_skinport_items_payload([AK_ITEM, conflicting], "EUR", FETCHED_AT)
        assert exc.value.code == "provider_invalid_response"
        # Identical duplicates are harmless.
        assert len(parse_skinport_items_payload([AK_ITEM, AK_ITEM], "EUR", FETCHED_AT)) == 1

    def test_currency_mismatch_is_rejected(self):
        with pytest.raises(MarketError) as exc:
            parse_skinport_items_payload(
                [{**AK_ITEM, "currency": "USD"}], "EUR", FETCHED_AT
            )
        assert exc.value.code == "provider_currency_mismatch"
        with pytest.raises(MarketError) as exc:
            parse_skinport_sales_payload(
                [{"market_hash_name": "Glove Case", "currency": "USD"}], "EUR", FETCHED_AT
            )
        assert exc.value.code == "provider_currency_mismatch"

    def test_unusable_entries_are_skipped_not_merged(self):
        payload = [
            {"market_hash_name": None, "currency": "EUR"},
            "not-a-dict",
            {"market_hash_name": "★ Karambit | Doppler (Factory New)", "version": 2},
            {"market_hash_name": "Weird::Name"},
            DOPPLER_BLACK_PEARL,
        ]
        items = parse_skinport_items_payload(payload, "EUR", FETCHED_AT)
        assert list(items) == ["★ Talon Knife | Doppler (Minimal Wear)::black-pearl"]
        # The generic Doppler key was never created from the malformed row.
        assert "★ Karambit | Doppler (Factory New)" not in items

    def test_quantity_and_volume_bounds(self):
        payload = [
            {**AK_ITEM, "quantity": -1},
            {**DOPPLER_PHASE_2, "quantity": 10**12},
        ]
        items = parse_skinport_items_payload(payload, "EUR", FETCHED_AT)
        assert items["AK-47 | Aquamarine Revenge (Battle-Scarred)"].quantity is None
        assert items["★ Talon Knife | Doppler (Minimal Wear)::phase-2"].quantity is None

    def test_provider_urls_are_validated(self):
        payload = [
            {
                **AK_ITEM,
                "item_page": "javascript:alert(1)",
                "market_page": "http://skinport.com/market/not-https",
            },
            {
                **DOPPLER_PHASE_2,
                "item_page": "https://evil.example.com/item",
                "market_page": "https://user:pass@skinport.com/x",
            },
        ]
        items = parse_skinport_items_payload(payload, "EUR", FETCHED_AT)
        ak = items["AK-47 | Aquamarine Revenge (Battle-Scarred)"]
        assert ak.itemPage is None and ak.marketPage is None
        phase2 = items["★ Talon Knife | Doppler (Minimal Wear)::phase-2"]
        assert phase2.itemPage is None and phase2.marketPage is None

    def test_item_count_limit(self):
        with pytest.raises(MarketError) as exc:
            parse_skinport_items_payload(
                [AK_ITEM, DOPPLER_PHASE_2], "EUR", FETCHED_AT, max_items=1
            )
        assert exc.value.code == "provider_payload_too_large"


# --------------------------------------------------------------------------
# Snapshot builders
# --------------------------------------------------------------------------
class TestSnapshotBuilders:
    def _items(self):
        return parse_skinport_items_payload(
            [AK_ITEM, DOPPLER_PHASE_2, DOPPLER_BLACK_PEARL], "EUR", FETCHED_AT
        )

    def test_catalog_indexes_are_precomputed(self):
        snapshot = build_catalog_snapshot(
            provider="skinport",
            currency="EUR",
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=self._items(),
            max_items=100,
        )
        assert len(snapshot) == 3
        assert list(snapshot.ordered_lower) == sorted(point.skinKey.lower() for point in snapshot.ordered)
        assert snapshot.has_variants("★ Talon Knife | Doppler (Minimal Wear)")
        assert not snapshot.has_variants("AK-47 | Aquamarine Revenge (Battle-Scarred)")

    def test_empty_and_oversized_snapshots_are_rejected(self):
        with pytest.raises(MarketError) as exc:
            build_catalog_snapshot(
                provider="skinport",
                currency="EUR",
                fetched_at=FETCHED_AT,
                fetched_at_epoch=1.0,
                items={},
                max_items=10,
            )
        assert exc.value.code == "provider_empty_response"
        with pytest.raises(MarketError) as exc:
            build_catalog_snapshot(
                provider="skinport",
                currency="EUR",
                fetched_at=FETCHED_AT,
                fetched_at_epoch=1.0,
                items=self._items(),
                max_items=1,
            )
        assert exc.value.code == "provider_payload_too_large"

    def test_sales_snapshot_indexes(self):
        sales = parse_skinport_sales_payload(
            [
                {"market_hash_name": "Glove Case", "last_24_hours": {"median": 5}},
                {
                    "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
                    "version": "Phase 2",
                    "last_24_hours": {"median": 2000},
                },
            ],
            "EUR",
            FETCHED_AT,
        )
        snapshot = build_sales_snapshot(
            provider="skinport",
            currency="EUR",
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=sales,
            max_items=10,
        )
        assert snapshot.has_variants("★ Talon Knife | Doppler (Minimal Wear)")


# --------------------------------------------------------------------------
# Limiter (process-local mirror of the persistent semantics)
# --------------------------------------------------------------------------
class TestMemoryLimiter:
    def test_pacing_quota_and_monotonic_cooldown(self):
        limiter = MemoryMarketLimiter(
            max_per_window=2, window_seconds=300.0, catalog_refresh_seconds=330.0
        )
        assert limiter.reserve("catalog", now=100.0).allowed is True
        # Per-dataset pacing blocks an immediate second catalog refresh...
        paced = limiter.reserve("catalog", now=105.0)
        assert paced.allowed is False and paced.reason == "pacing"
        # ...but sales history has its own slot.
        assert limiter.reserve("sales", now=105.0).allowed is True
        # Cooldown is never shortened, and outlasts a shorter request.
        first = limiter.start_cooldown(3600.0, now=200.0)
        second = limiter.start_cooldown(10.0, now=210.0)
        assert second == first
        denied = limiter.reserve("sales", now=220.0)
        assert denied.allowed is False and denied.reason == "cooldown"
        assert denied.retry_after > 3000

    def test_denied_pacing_does_not_spend_quota(self):
        limiter = MemoryMarketLimiter(max_per_window=2, catalog_refresh_seconds=330.0)
        assert limiter.reserve("catalog", now=100.0).allowed
        assert limiter.snapshot(now=101.0)["used"] == 1
        assert limiter.reserve("catalog", now=101.0).allowed is False
        assert limiter.snapshot(now=101.0)["used"] == 1

    def test_window_roll_and_quota(self):
        limiter = MemoryMarketLimiter(max_per_window=1, window_seconds=300.0)
        assert limiter.reserve("catalog", now=100.0).allowed
        assert limiter.reserve("sales", now=100.0).reason == "quota"
        # Window rolls after 300 s, and pacing has expired by then too.
        assert limiter.reserve("sales", now=401.0).allowed

    def test_documented_limits_cannot_be_weakened(self):
        budget, window = effective_limits(10_000, 5.0)
        assert budget == DOCUMENTED_MAX_REQUESTS_PER_WINDOW
        assert window == DOCUMENTED_WINDOW_SECONDS
        limiter = MemoryMarketLimiter(max_per_window=500, window_seconds=1.0)
        assert limiter.snapshot()["budget"] == DOCUMENTED_MAX_REQUESTS_PER_WINDOW
        assert limiter.snapshot()["windowSeconds"] == DOCUMENTED_WINDOW_SECONDS

    def test_cooldown_escalation_is_capped(self):
        assert cooldown_delay(0, None) == MIN_COOLDOWN_SECONDS
        assert cooldown_delay(1, None) == MIN_COOLDOWN_SECONDS * 2
        assert cooldown_delay(10, None) == 3600.0
        assert cooldown_delay(0, 4000.0) == 4000.0  # Retry-After raises, never lowers

    def test_unknown_dataset_is_rejected(self):
        with pytest.raises(ValueError):
            MemoryMarketLimiter().reserve("everything")


# --------------------------------------------------------------------------
# Cache behaviour
# --------------------------------------------------------------------------
class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class TestSnapshotCache:
    def test_single_flight(self):
        async def run():
            cache: SnapshotCache[str] = SnapshotCache(ttl_seconds=60)
            calls = 0

            async def loader():
                nonlocal calls
                calls += 1
                await asyncio.sleep(0.01)
                return "v1"

            results = await asyncio.gather(
                cache.get_or_refresh("k", loader),
                cache.get_or_refresh("k", loader),
            )
            assert calls == 1
            assert results == [("v1", False), ("v1", False)]

        asyncio.run(run())

    def test_cancelled_caller_does_not_cancel_shared_refresh(self):
        """Regression: one caller's cancellation cancelled the shared task.

        The second caller used to receive ``CancelledError`` even though it
        never cancelled anything.
        """
        async def run():
            cache: SnapshotCache[str] = SnapshotCache(ttl_seconds=60)
            gate = asyncio.Event()

            async def loader():
                await gate.wait()
                return "payload"

            first = asyncio.create_task(cache.get_or_refresh("k", loader))
            second = asyncio.create_task(cache.get_or_refresh("k", loader))
            await asyncio.sleep(0)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            gate.set()
            data, stale = await asyncio.wait_for(second, 1.0)
            assert (data, stale) == ("payload", False)
            assert cache.get("k").data == "payload"

        asyncio.run(run())

    def test_invalid_payload_cannot_replace_a_good_snapshot(self):
        async def run():
            clock = _Clock()
            cache: SnapshotCache[str] = SnapshotCache(
                ttl_seconds=10, max_stale_seconds=60, clock=clock
            )

            async def good():
                return "GOOD"

            assert await cache.get_or_refresh("k", good, validate=lambda v: v == "GOOD") == ("GOOD", False)

            async def empty():
                return "EMPTY"

            clock.now += 20
            data, stale = await cache.get_or_refresh(
                "k", empty, validate=lambda v: v == "GOOD"
            )
            assert (data, stale) == ("GOOD", True)
            assert cache.get("k").data == "GOOD"

        asyncio.run(run())

    def test_stale_retention_is_bounded(self):
        async def run():
            clock = _Clock()
            cache: SnapshotCache[str] = SnapshotCache(
                ttl_seconds=10, max_stale_seconds=30, clock=clock
            )

            async def good():
                return "GOOD"

            await cache.get_or_refresh("k", good)
            clock.now += 20

            async def boom():
                raise RuntimeError("upstream down")

            assert (await cache.get_or_refresh("k", boom)) == ("GOOD", True)

            clock.now += 100
            with pytest.raises(RuntimeError):
                await cache.get_or_refresh("k", boom)

        asyncio.run(run())

    def test_entries_and_refresh_concurrency_are_bounded(self):
        async def run():
            cache: SnapshotCache[int] = SnapshotCache(
                ttl_seconds=60, max_entries=2, max_concurrent_refreshes=1
            )
            active = 0
            peak = 0

            async def loader(value):
                async def _load():
                    nonlocal active, peak
                    active += 1
                    peak = max(peak, active)
                    await asyncio.sleep(0.01)
                    active -= 1
                    return value

                return _load

            for index in range(4):
                await cache.get_or_refresh(f"k{index}", await loader(index))
            assert len(cache.keys()) == 2

            await asyncio.gather(
                *[
                    cache.get_or_refresh(f"r{index}", await loader(index))
                    for index in range(4)
                ]
            )
            assert peak == 1

        asyncio.run(run())

    def test_fresh_snapshot_skips_the_loader(self):
        async def run():
            cache: SnapshotCache[str] = SnapshotCache(ttl_seconds=60)
            calls = 0

            async def loader():
                nonlocal calls
                calls += 1
                return "v"

            await cache.get_or_refresh("k", loader)
            await cache.get_or_refresh("k", loader)
            assert calls == 1

        asyncio.run(run())


# --------------------------------------------------------------------------
# Pricing service
# --------------------------------------------------------------------------
def _items(*payload):
    return parse_skinport_items_payload(list(payload), "EUR", FETCHED_AT)


def _sales(*payload):
    return parse_skinport_sales_payload(list(payload), "EUR", FETCHED_AT)


class StubProvider:
    name = "skinport"

    def __init__(self, items=None, sales=None, error=None):
        self.calls = {"catalog": 0, "sales": 0}
        self._items = items if items is not None else _items(AK_ITEM)
        self._sales = sales if sales is not None else _sales({"market_hash_name": "Glove Case"})
        self._error = error

    async def fetch_catalog(self, currency="EUR"):
        self.calls["catalog"] += 1
        if self._error is not None:
            raise self._error
        return build_catalog_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=self._items,
            max_items=1000,
        )

    async def fetch_sales_history(self, currency="EUR"):
        self.calls["sales"] += 1
        if self._error is not None:
            raise self._error
        return build_sales_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=self._sales,
            max_items=1000,
        )


@pytest.fixture
def active_market(monkeypatch):
    monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
    monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
    monkeypatch.setattr(settings, "market_pricing_provider", "skinport")
    monkeypatch.setattr(settings, "market_pricing_currency_allowlist", "EUR")


class TestPricingService:
    def test_disabled_by_default(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        service = PricingService()
        capabilities = service.capabilities()
        assert capabilities.enabled is False
        assert capabilities.state == "disabled"
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert exc.value.code == "provider_disabled"

    def test_unauthorized_and_misconfigured_states(self, monkeypatch, active_market):
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        assert PricingService().provider_state() == "unauthorized"
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        monkeypatch.setattr(settings, "market_pricing_provider", "unknown-vendor")
        service = PricingService()
        capabilities = service.capabilities()
        assert capabilities.state == "misconfigured"
        assert capabilities.enabled is False
        assert capabilities.provider == "none"
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert exc.value.code == "provider_misconfigured"

    def test_disabled_provider_cannot_serve_cached_data(self, monkeypatch, active_market):
        provider = StubProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        assert asyncio.run(service.get_item_price("AK-47 | Aquamarine Revenge (Battle-Scarred)")).status == "fresh"
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_item_price("AK-47 | Aquamarine Revenge (Battle-Scarred)"))
        assert exc.value.code == "provider_disabled"

    def test_catalog_and_sales_refresh_independently(self, active_market):
        provider = StubProvider()
        limiter = MemoryMarketLimiter(catalog_refresh_seconds=330.0, sales_refresh_seconds=330.0)
        service = PricingService(provider=provider, limiter=limiter)

        asyncio.run(service.get_catalog())
        # Regression: the old global pacing made this sales refresh a 503.
        asyncio.run(service.get_sales_history("Glove Case"))
        assert provider.calls == {"catalog": 1, "sales": 1}

    def test_ambiguous_doppler_never_receives_generic_price(self, active_market):
        provider = StubProvider(items=_items(DOPPLER_PHASE_2))
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        generic = asyncio.run(service.get_item_price("★ Talon Knife | Doppler (Minimal Wear)"))
        assert generic.status == "unavailable"
        assert generic.variantAmbiguous is True
        assert generic.suggestedPriceMinor is None

        phase = asyncio.run(
            service.get_item_price("★ Talon Knife | Doppler (Minimal Wear)::phase-2")
        )
        assert phase.status == "fresh"
        assert phase.suggestedPriceMinor == 231087

        # A phase the provider never quoted is unavailable — and it is not
        # "ambiguous", because the caller *did* name a variant.
        pearl = asyncio.run(
            service.get_item_price("★ Talon Knife | Doppler (Minimal Wear)::black-pearl")
        )
        assert pearl.status == "unavailable"
        assert pearl.variantAmbiguous is False
        assert pearl.suggestedPriceMinor is None

    def test_generic_row_is_flagged_when_variants_exist(self, active_market):
        generic = {
            **AK_ITEM,
            "market_hash_name": "★ Karambit | Doppler (Factory New)",
            "version": None,
        }
        variant = {
            **generic,
            "version": "Phase 2",
            "suggested_price": Decimal("2500.00"),
        }
        provider = StubProvider(items=_items(generic, variant))
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        point = asyncio.run(service.get_item_price("★ Karambit | Doppler (Factory New)"))
        assert point.status == "fresh"
        assert point.variantAmbiguous is True

    def test_batch_dedupes_and_bounds(self, active_market):
        provider = StubProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        key = "AK-47 | Aquamarine Revenge (Battle-Scarred)"
        response = asyncio.run(service.get_batch_prices([key, key]))
        assert list(response.items) == [key]
        assert response.status == "fresh"

        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_batch_prices([key] * 101))
        assert exc.value.code == "invalid_request"

    def test_currency_policy(self, active_market, monkeypatch):
        provider = StubProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog(currency="XYZ"))
        assert exc.value.code == "unsupported_currency"
        # USD is a supported code but not enabled for this deployment.
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog(currency="USD"))
        assert exc.value.code == "unsupported_currency"

        # Phase 03.1.2: this MVP serves exactly one currency. Enabling a second
        # one used to let either currency consume the single per-dataset pacing
        # slot and starve the other, so the configuration is refused outright
        # instead of being served badly.
        monkeypatch.setattr(settings, "market_pricing_currency_allowlist", "EUR,USD")
        assert settings.market_pricing_configuration_problem() == "multi_currency"
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog(currency="USD"))
        assert exc.value.code == "provider_misconfigured"
        assert service.capabilities().state == "misconfigured"
        assert provider.calls["catalog"] == 0

        # One non-default currency is a supported configuration.
        monkeypatch.setattr(settings, "market_pricing_currency_allowlist", "USD")
        monkeypatch.setattr(settings, "market_pricing_default_currency", "USD")
        assert asyncio.run(service.get_catalog(currency="USD")).currency == "USD"

    def test_invalid_skin_keys_are_rejected_before_any_fetch(self, active_market):
        provider = StubProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        for bad in ("Weird::Name", "Name::", "a" * 400):
            with pytest.raises(MarketError) as exc:
                asyncio.run(service.get_item_price(bad))
            assert exc.value.code == "invalid_skin_key"
        assert provider.calls["catalog"] == 0

    def test_stale_snapshot_is_reported_and_timestamped(self, active_market, monkeypatch):
        provider = StubProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        # Every snapshot counts as expired, so each read attempts a refresh.
        service._catalog_cache = SnapshotCache(ttl_seconds=0.0, max_stale_seconds=3600.0)
        asyncio.run(service.get_catalog())
        provider._error = RuntimeError("upstream down")
        response = asyncio.run(service.get_catalog())
        assert response.status == "stale"
        assert response.lastSyncAt == FETCHED_AT
        assert all(item.status == "stale" for item in response.items)

    def test_rate_limit_error_records_a_cooldown(self, active_market):
        limiter = MemoryMarketLimiter()
        error = MarketError(
            "provider_rate_limited",
            "Skinport rate limit reached; cooling down.",
            status_code=503,
            retry_after=330,
        )
        provider = StubProvider(error=error)
        service = PricingService(provider=provider, limiter=limiter)
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog())
        assert exc.value.code == "provider_rate_limited"
        assert limiter.cooldown_remaining() >= 300

    def test_unavailable_limiter_fails_closed(self, active_market):
        from app.services.pricing.limiter import MarketLimiterUnavailable

        class BrokenLimiter(MemoryMarketLimiter):
            def reserve(self, dataset, now=None):
                raise MarketLimiterUnavailable("down")

        provider = StubProvider()
        service = PricingService(provider=provider, limiter=BrokenLimiter())
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog())
        assert exc.value.code == "limiter_unavailable"
        assert provider.calls["catalog"] == 0

    def test_cooldown_persistence_failure_fails_closed(self, active_market):
        from app.services.pricing.limiter import MarketLimiterUnavailable

        class CooldownBroken(MemoryMarketLimiter):
            def start_cooldown(self, seconds=None, now=None):
                raise MarketLimiterUnavailable("down")

        error = MarketError(
            "provider_rate_limited", "limited", status_code=503, retry_after=330
        )
        provider = StubProvider(error=error)
        service = PricingService(provider=provider, limiter=CooldownBroken())
        with pytest.raises(MarketError) as exc:
            asyncio.run(service.get_catalog())
        assert exc.value.code == "limiter_unavailable"

    def test_sales_history_without_variant_identity_is_not_fabricated(self, active_market):
        sales = _sales(
            {
                "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
                "version": "Phase 2",
                "last_24_hours": {"median": Decimal("2000")},
            }
        )
        provider = StubProvider(sales=sales)
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        generic = asyncio.run(service.get_sales_history("★ Talon Knife | Doppler (Minimal Wear)"))
        assert generic.status == "unavailable"
        assert generic.variantAmbiguous is True
        assert generic.isAggregatedOnly is True
        specific = asyncio.run(
            service.get_sales_history("★ Talon Knife | Doppler (Minimal Wear)::phase-2")
        )
        assert specific.status == "fresh"
        assert specific.last24Hours.medianMinor == 200000

    def test_capabilities_reports_policy_not_secrets(self, active_market):
        service = PricingService(provider=StubProvider(), limiter=MemoryMarketLimiter())
        payload = service.capabilities().model_dump()
        assert payload["storageMode"] == "memory"
        assert payload["supportedCurrencies"] == ["EUR"]
        assert payload["state"] == "active"
        assert "client_secret" not in payload
        assert payload["decoderAvailable"] is True
        assert payload["catalogRefreshSeconds"] >= 300
        assert payload["salesRefreshSeconds"] >= 300
        assert payload["maxStaleSeconds"] >= 300

    def test_monotonic_clock_is_used_for_snapshot_age(self, active_market):
        service = PricingService(provider=StubProvider(), limiter=MemoryMarketLimiter())
        asyncio.run(service.get_catalog())
        age = service._catalog_cache.snapshot_age("catalog:EUR")
        assert age is not None and age < time.monotonic()
