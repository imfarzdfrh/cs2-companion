"""Phase 03.1.2 release gate: reproductions for the six remaining edge cases.

Every test here was written to *fail* against Phase 03.1.1 (`15d5c0e`) and
then kept as the regression evidence for the fix:

1. oversized **chunked** request bodies (no ``Content-Length``) reached the
   JSON parser — only the declared length was checked;
2. a 429 whose cooldown could not be persisted left nothing behind, so the
   first request after the database recovered went straight back upstream;
3. authorization revoked while a shared refresh was in flight was not
   re-checked before the refreshed snapshot was returned;
4. a cooldown recorded by *another* replica after our reservation was
   invisible, because the pre-send check read a process-local cache;
5. a second enabled currency consumed the single per-dataset pacing slot, so
   users of the default currency received ``provider_pacing`` 503s;
6. a service built while the provider was disabled kept its process-local
   limiter after the owner enabled the provider — active operation with a
   limiter that does not bound replicas.

Resource tests at the end bound peak memory, pending refreshes and stale
retention, and pin the documented Brotli transient allocation behaviour.
"""

import asyncio
import json
import time
import tracemalloc
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api.market import (
    api_rate_limiter,
    get_market_service,
    reset_market_service,
)
from app.api.security import digest
from app.core.config import settings
from app.main import app, buckets
from app.models.database import Base, Session, User, db_session
from app.services.pricing.cache import SnapshotCache
from app.services.pricing.errors import MarketError
from app.services.pricing.limiter import (
    DbMarketLimiter,
    MemoryMarketLimiter,
    MarketLimiterUnavailable,
    market_provider_limiter,
    market_provider_pacing,
)
from app.services.pricing.providers.base import (
    build_catalog_snapshot,
    build_sales_snapshot,
)
from app.services.pricing.providers.skinport import (
    decode_brotli_bounded,
    parse_skinport_items_payload,
    parse_skinport_sales_payload,
)
from app.services.pricing.service import PricingService

ALICE = "76561198000000000"
FETCHED_AT = "2026-12-28T00:00:00+00:00"
KEY = "AK-47 | Redline (Field-Tested)"
ITEMS = [
    {"market_hash_name": KEY, "currency": "EUR", "suggested_price": 12.5, "quantity": 4}
]
SALES = [{"market_hash_name": KEY, "last_24_hours": {"median": 12.4, "volume": 2}}]


# --------------------------------------------------------------------------- #
# shared helpers
# --------------------------------------------------------------------------- #
def sqlite_url(tmp_path, name="gate.db"):
    return f"sqlite:///{tmp_path / name}"


def create_limiter_schema(url):
    engine = create_engine(url, connect_args={"timeout": 30})
    market_provider_limiter.create(engine)
    market_provider_pacing.create(engine)
    engine.dispose()


class CountingProvider:
    """Stub provider that records every attempt and can block on demand."""

    name = "skinport"

    def __init__(self, currency="EUR", block: asyncio.Event | None = None):
        self.calls = {"catalog": 0, "sales": 0}
        self.currency = currency
        self.block = block

    async def fetch_catalog(self, currency="EUR"):
        self.calls["catalog"] += 1
        if self.block is not None:
            await self.block.wait()
        items = parse_skinport_items_payload(ITEMS, currency, FETCHED_AT)
        return build_catalog_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=time.time(),
            items=items,
            max_items=1000,
        )

    async def fetch_sales_history(self, currency="EUR"):
        self.calls["sales"] += 1
        if self.block is not None:
            await self.block.wait()
        items = parse_skinport_sales_payload(SALES, currency, FETCHED_AT)
        return build_sales_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=time.time(),
            items=items,
            max_items=1000,
        )


class RateLimitedProvider(CountingProvider):
    """Returns HTTP 429 and can break the limiter store at the worst moment."""

    def __init__(self, break_store_at: str | None = None):
        super().__init__()
        self.break_store_at = break_store_at

    async def fetch_catalog(self, currency="EUR"):
        self.calls["catalog"] += 1
        if self.break_store_at is not None:
            url, self.break_store_at = self.break_store_at, None
            engine = create_engine(url)
            with engine.begin() as conn:
                conn.execute(text("DROP TABLE market_provider_limiter"))
                conn.execute(text("DROP TABLE market_provider_pacing"))
            engine.dispose()
        raise MarketError(
            "provider_rate_limited",
            "Skinport returned HTTP 429.",
            status_code=503,
            retry_after=600,
        )


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    """Authenticated client whose service uses a stub provider."""
    engine = create_engine(
        sqlite_url(tmp_path, "api.db"),
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        user = User(steam_id=ALICE, nickname="alice")
        db.add(user)
        db.flush()
        db.add(
            Session(
                token_hash=digest("alice-token"),
                user_id=user.id,
                csrf="csrf-alice-token",
                expires=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()

    def override():
        with factory() as db:
            yield db

    app.dependency_overrides[db_session] = override
    monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
    monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
    monkeypatch.setattr(settings, "market_pricing_provider", "skinport")
    monkeypatch.setattr(settings, "market_pricing_currency_allowlist", "EUR")
    monkeypatch.setattr(settings, "market_pricing_api_rate_limit_per_minute", 120)
    buckets.clear()
    with api_rate_limiter._lock:
        api_rate_limiter._hits.clear()

    provider = CountingProvider()
    reset_market_service(PricingService(provider=provider, limiter=MemoryMarketLimiter()))

    with TestClient(app) as client:
        client.cookies.set("cs2_session", "alice-token")
        client.headers["X-CSRF-Token"] = "csrf-alice-token"
        yield client, provider

    app.dependency_overrides.clear()
    reset_market_service(None)
    engine.dispose()


# --------------------------------------------------------------------------- #
# 1. chunked bodies without Content-Length
# --------------------------------------------------------------------------- #
class TestChunkedBodyLimit:
    def test_chunked_body_is_rejected_before_json_parsing(self, api_client):
        """A body with no Content-Length must still be bounded."""
        client, provider = api_client
        cap = settings.market_pricing_max_batch_body_bytes
        # Valid JSON, far above the cap, streamed in chunks: `[<spaces>"KEY"]`.
        payload = b'[' + b" " * (cap * 8) + json.dumps(KEY).encode() + b"]"

        def chunks():
            for index in range(0, len(payload), 4096):
                yield payload[index : index + 4096]

        response = client.post(
            "/v1/market/prices/batch",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["code"] == "payload_too_large"
        # And nothing reached the provider: the request was rejected first.
        assert provider.calls == {"catalog": 0, "sales": 0}

    def test_chunked_body_within_the_cap_is_accepted(self, api_client):
        client, _ = api_client
        payload = json.dumps({"keys": [KEY]}).encode()

        def chunks():
            yield payload[:10]
            yield payload[10:]

        response = client.post(
            "/v1/market/prices/batch",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 200, response.text
        assert list(response.json()["items"]) == [KEY]

    def test_declared_length_over_the_cap_is_rejected(self, api_client):
        client, provider = api_client
        cap = settings.market_pricing_max_batch_body_bytes
        response = client.post(
            "/v1/market/prices/batch",
            content=b'{"keys": ["' + b"A" * (cap + 64) + b'"]}',
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert provider.calls == {"catalog": 0, "sales": 0}


# --------------------------------------------------------------------------- #
# 2. cooldown persistence failure, then the database recovers
# --------------------------------------------------------------------------- #
class TestCooldownPersistenceFailure:
    def test_lost_cooldown_still_blocks_upstream_after_recovery(self, tmp_path, monkeypatch):
        url = sqlite_url(tmp_path)
        create_limiter_schema(url)
        limiter = DbMarketLimiter(url, provider="skinport")
        assert limiter.reserve("catalog").allowed is True

        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE market_provider_limiter"))
            conn.execute(text("DROP TABLE market_provider_pacing"))
        engine.dispose()

        with pytest.raises(MarketLimiterUnavailable):
            limiter.start_cooldown(600)

        # The database comes back.
        create_limiter_schema(url)

        reservation = limiter.reserve("sales")
        assert reservation.allowed is False, "a lost cooldown must still block upstream"
        assert reservation.reason == "cooldown"
        assert reservation.retry_after >= 300

    def test_send_is_blocked_after_a_lost_cooldown(self, tmp_path, monkeypatch):
        """Service level: no second upstream call after a 429 we could not store."""
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        url = sqlite_url(tmp_path)
        create_limiter_schema(url)
        limiter = DbMarketLimiter(url, provider="skinport")
        # The store disappears exactly when the 429 must be recorded.
        provider = RateLimitedProvider(break_store_at=url)
        service = PricingService(provider=provider, limiter=limiter)

        with pytest.raises(MarketError) as first:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert first.value.code == "limiter_unavailable"
        assert provider.calls["catalog"] == 1

        # The store comes back. The cooldown from the *failed* write still
        # applies, so neither attempt below may reach the provider.
        create_limiter_schema(url)
        for _ in range(2):
            with pytest.raises(MarketError) as blocked:
                asyncio.run(service.get_catalog(currency="EUR"))
            assert blocked.value.code in {"provider_rate_limited", "limiter_unavailable"}
        assert provider.calls["catalog"] == 1, "a lost cooldown must not allow a retry"


# --------------------------------------------------------------------------- #
# 3. authorization revoked while a shared refresh is in flight
# --------------------------------------------------------------------------- #
class TestRevokedDuringRefresh:
    def test_refreshed_snapshot_is_not_returned_after_revocation(
        self, monkeypatch
    ):
        async def scenario():
            gate = asyncio.Event()
            provider = CountingProvider(block=gate)
            service = PricingService(provider=provider, limiter=MemoryMarketLimiter())

            task = asyncio.create_task(service.get_catalog(currency="EUR"))
            while provider.calls["catalog"] == 0:
                await asyncio.sleep(0)

            monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
            gate.set()
            with pytest.raises(MarketError) as excinfo:
                await task
            return excinfo.value

        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        try:
            error = asyncio.run(scenario())
        finally:
            monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        assert error.code == "provider_unauthorized"
        assert error.status_code == 503

    def test_cached_snapshot_is_not_served_after_revocation(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        provider = CountingProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())

        asyncio.run(service.get_catalog(currency="EUR"))
        assert provider.calls["catalog"] == 1

        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        cache = service._catalog_cache
        cache._snapshots["catalog:EUR"] = cache.get("catalog:EUR")  # keep it fresh
        with pytest.raises(MarketError) as excinfo:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert excinfo.value.code == "provider_unauthorized"
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)


# --------------------------------------------------------------------------- #
# 4. cooldown recorded by another process after our reservation
# --------------------------------------------------------------------------- #
class TestCrossProcessCooldown:
    def test_cooldown_from_another_replica_blocks_the_send(self, tmp_path, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        url = sqlite_url(tmp_path)
        create_limiter_schema(url)
        mine = DbMarketLimiter(url, provider="skinport")
        other = DbMarketLimiter(url, provider="skinport")
        provider = CountingProvider()

        class RacingLimiter(DbMarketLimiter):
            """Loses the race exactly once: a peer records a cooldown."""

            def reserve(self, dataset, now=None):
                reservation = super().reserve(dataset, now=now)
                if reservation.allowed:
                    other.start_cooldown(600)
                return reservation

        racing = RacingLimiter(url, provider="skinport")
        service = PricingService(provider=provider, limiter=racing)
        with pytest.raises(MarketError) as excinfo:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert excinfo.value.code == "provider_rate_limited"
        assert (excinfo.value.retry_after or 0) >= 300
        assert provider.calls["catalog"] == 0, "the provider must not be called"

        # An authoritative read sees the peer's deadline as well.
        assert mine.cooldown_remaining(refresh=True) >= 300

    def test_authoritative_cooldown_read_is_used_before_sending(self, tmp_path):
        url = sqlite_url(tmp_path)
        create_limiter_schema(url)
        mine = DbMarketLimiter(url, provider="skinport")
        other = DbMarketLimiter(url, provider="skinport")
        assert mine.reserve("catalog").allowed is True
        assert mine.cooldown_remaining() == 0  # process-local view is empty
        other.start_cooldown(900)
        # After the fix this consults the store, not just the local cache.
        assert mine.cooldown_remaining(refresh=True) >= 800


# --------------------------------------------------------------------------- #
# 5. dataset pacing with more than one enabled currency
# --------------------------------------------------------------------------- #
class TestCurrencyPolicy:
    def test_two_enabled_currencies_are_rejected_as_misconfigured(
        self, api_client, monkeypatch
    ):
        client, provider = api_client
        monkeypatch.setattr(settings, "market_pricing_currency_allowlist", "EUR,USD")

        capabilities = client.get("/v1/market/capabilities").json()
        assert capabilities["state"] == "misconfigured"
        assert "single currency" in capabilities["note"].lower()

        response = client.get("/v1/market/catalog?currency=EUR")
        assert response.status_code == 503
        assert response.json()["code"] == "provider_misconfigured"
        assert provider.calls == {"catalog": 0, "sales": 0}

    def test_single_currency_is_active(self, api_client):
        client, provider = api_client
        assert client.get("/v1/market/capabilities").json()["state"] == "active"
        assert client.get("/v1/market/catalog?currency=EUR").status_code == 200
        assert provider.calls["catalog"] == 1


# --------------------------------------------------------------------------- #
# 6. memory limiter retained after disabled -> active
# --------------------------------------------------------------------------- #
class TestLimiterModeTransition:
    def test_enabling_the_provider_swaps_to_the_persistent_limiter(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        reset_market_service(None)
        disabled_service = get_market_service()
        assert isinstance(disabled_service._limiter, MemoryMarketLimiter)

        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        monkeypatch.setattr(settings, "market_pricing_provider", "skinport")
        active_service = get_market_service()
        assert isinstance(active_service._limiter, DbMarketLimiter)
        assert active_service is not disabled_service

        capabilities = active_service.capabilities()
        assert capabilities.limiterMode == "persistent"

        reset_market_service(None)
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)

    def test_active_state_never_uses_the_memory_limiter(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
        monkeypatch.setattr(settings, "market_pricing_provider", "skinport")
        reset_market_service(None)
        service = get_market_service()
        assert service.capabilities().limiterMode == "persistent"
        assert isinstance(service._limiter, DbMarketLimiter)
        service._limiter.dispose()
        reset_market_service(None)
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)


# --------------------------------------------------------------------------- #
# resource bounds
# --------------------------------------------------------------------------- #
def _catalog_items(count: int):
    return [
        {
            "market_hash_name": f"AK-47 | Redline (Field-Tested) #{index}",
            "currency": "EUR",
            "suggested_price": 12.5,
            "min_price": 12.0,
            "quantity": 7,
        }
        for index in range(count)
    ]


class TestResourceBounds:
    def test_concurrent_max_size_refreshes_are_memory_bounded(self):
        """Two simultaneous large refreshes stay within a measured bound.

        Per-item cost measured on this build (CPython 3.11, tracemalloc):
        ~3.0 KiB retained per catalog item, ~5.7 KiB per sales aggregate.
        The bound below is those measured costs plus a generous transient
        allowance, so an accidental unbounded copy (or a second full parse
        kept alive) fails the test.
        """
        count = 4000
        rows = _catalog_items(count)
        sales_rows = [
            {
                "market_hash_name": row["market_hash_name"],
                "currency": "EUR",
                "last_24_hours": {"median": 1.0, "volume": 1},
                "last_7_days": {"median": 1.0, "volume": 2},
                "last_30_days": {"median": 1.0, "volume": 3},
                "last_90_days": {"median": 1.0, "volume": 4},
            }
            for row in rows
        ]

        async def refresh(dataset: str):
            if dataset == "catalog":
                items = parse_skinport_items_payload(rows, "EUR", FETCHED_AT)
                return build_catalog_snapshot(
                    provider="skinport",
                    currency="EUR",
                    fetched_at=FETCHED_AT,
                    fetched_at_epoch=time.time(),
                    items=items,
                    max_items=count,
                )
            sales_items = parse_skinport_sales_payload(sales_rows, "EUR", FETCHED_AT)
            return build_sales_snapshot(
                provider="skinport",
                currency="EUR",
                fetched_at=FETCHED_AT,
                fetched_at_epoch=time.time(),
                items=sales_items,
                max_items=count,
            )

        cache: SnapshotCache = SnapshotCache(
            ttl_seconds=300,
            max_stale_seconds=3600,
            max_entries=2,
            max_concurrent_refreshes=2,
        )

        async def run():
            return await asyncio.gather(
                cache.get_or_refresh("catalog:EUR", lambda: refresh("catalog")),
                cache.get_or_refresh("sales:EUR", lambda: refresh("sales")),
            )

        tracemalloc.start()
        try:
            asyncio.run(run())
            retained, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        expected = count * (3.0 + 5.7) * 1024
        assert len(cache.get("catalog:EUR").data) == count
        assert len(cache.get("sales:EUR").data) == count
        assert peak <= expected * 1.6 + 16 * 1024 * 1024, (
            f"peak {peak / 1e6:.1f} MB exceeded the measured bound "
            f"({expected / 1e6:.1f} MB expected for {count} items)"
        )

    def test_pending_refreshes_are_bounded(self):
        """The semaphore caps simultaneous upstream retrievals."""
        running = 0
        peak = 0
        release = asyncio.Event()

        async def loader():
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await release.wait()
            running -= 1
            return "ok"

        cache: SnapshotCache = SnapshotCache(max_concurrent_refreshes=2)

        async def run():
            tasks = [
                asyncio.create_task(cache.get_or_refresh(f"k{index}", loader))
                for index in range(6)
            ]
            for _ in range(50):
                await asyncio.sleep(0.01)
            release.set()
            return await asyncio.gather(*tasks)

        results = asyncio.run(run())
        assert all(result == ("ok", False) for result in results)
        assert peak == 2, f"at most 2 concurrent upstream refreshes, saw {peak}"

    def test_stale_fallback_expires(self):
        """Last-known-good is served while allowed, then the error surfaces."""
        cache: SnapshotCache = SnapshotCache(ttl_seconds=0, max_stale_seconds=0.05)
        cache.put("catalog:EUR", "good")

        async def failing():
            raise MarketError("provider_timeout", "timed out", status_code=503)

        # Fresh-but-expired: within the stale window the good snapshot is used.
        data, stale = asyncio.run(cache.get_or_refresh("catalog:EUR", failing))
        assert (data, stale) == ("good", True)

        time.sleep(0.08)
        with pytest.raises(MarketError):
            asyncio.run(cache.get_or_refresh("catalog:EUR", failing))

    def test_brotli_bomb_is_rejected_with_a_bounded_peak(self):
        """Documented residual risk: transient allocation, but a hard reject."""
        import brotli

        bomb = brotli.compress(b"\x00" * (8 * 1024 * 1024))
        limit = 1024 * 1024
        tracemalloc.start()
        try:
            with pytest.raises(MarketError) as excinfo:
                decode_brotli_bounded(bomb, limit)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert excinfo.value.code == "provider_payload_too_large"
        # Residual risk, measured rather than assumed: the decoder hands back
        # a whole metablock at once, so the peak is ~the full expansion even
        # though the payload is rejected. The cap decides *acceptance*, not
        # the transient allocation; see docs/PHASE03_1_MARKET_PRICING.md.
        assert peak <= 8 * 1024 * 1024 * 1.1

    def test_no_upstream_work_for_disabled_provider(self, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        provider = CountingProvider()
        service = PricingService(provider=provider, limiter=MemoryMarketLimiter())
        with pytest.raises(MarketError) as excinfo:
            asyncio.run(service.get_catalog(currency="EUR"))
        assert excinfo.value.code == "provider_disabled"
        assert provider.calls == {"catalog": 0, "sales": 0}
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", True)
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", True)
