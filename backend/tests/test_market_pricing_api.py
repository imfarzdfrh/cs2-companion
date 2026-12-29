"""API-level tests for /v1/market/*: access control, validation, typed errors.

No live provider is involved: the router resolves a service backed by an
in-memory stub provider and the in-memory limiter.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.security import digest
from app.core.config import Settings, settings
from app.main import app, buckets
from app.models.database import Base, Session, User, db_session
from app.services.pricing.errors import MarketError
from app.services.pricing.limiter import MemoryMarketLimiter
from app.services.pricing.providers.base import (
    build_catalog_snapshot,
    build_sales_snapshot,
)
from app.services.pricing.providers.skinport import (
    parse_skinport_items_payload,
    parse_skinport_sales_payload,
)
from app.services.pricing.service import PricingService
from app.api.market import api_rate_limiter, reset_market_service

ALICE = "76561198000000000"
BOB = "76561198000000001"
FETCHED_AT = "2026-12-28T00:00:00+00:00"

ITEMS = [
    {
        "market_hash_name": "AK-47 | Aquamarine Revenge (Battle-Scarred)",
        "currency": "EUR",
        "suggested_price": 26.01,
        "min_price": 22,
        "quantity": 15,
    },
    {
        "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
        "version": "Phase 2",
        "currency": "EUR",
        "suggested_price": 2310.87,
    },
]
SALES = [{"market_hash_name": "Glove Case", "last_24_hours": {"median": 5.96, "volume": 3}}]


class StubProvider:
    name = "skinport"

    def __init__(self):
        self.calls = {"catalog": 0, "sales": 0}
        self.error = None

    async def fetch_catalog(self, currency="EUR"):
        self.calls["catalog"] += 1
        if self.error is not None:
            raise self.error
        items = parse_skinport_items_payload(ITEMS, currency, FETCHED_AT)
        return build_catalog_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=items,
            max_items=1000,
        )

    async def fetch_sales_history(self, currency="EUR"):
        self.calls["sales"] += 1
        if self.error is not None:
            raise self.error
        items = parse_skinport_sales_payload(SALES, currency, FETCHED_AT)
        return build_sales_snapshot(
            provider="skinport",
            currency=currency,
            fetched_at=FETCHED_AT,
            fetched_at_epoch=1.0,
            items=items,
            max_items=1000,
        )


@pytest.fixture
def provider():
    return StubProvider()


@pytest.fixture
def client(tmp_path, monkeypatch, provider):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'market-api.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    with factory() as db:
        for steam_id, token in ((ALICE, "alice-token"), (BOB, "bob-token")):
            user = User(steam_id=steam_id, nickname=steam_id[-4:])
            db.add(user)
            db.flush()
            db.add(
                Session(
                    token_hash=digest(token),
                    user_id=user.id,
                    csrf=f"csrf-{token}",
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

    limiter = MemoryMarketLimiter()
    reset_market_service(PricingService(provider=provider, limiter=limiter))
    buckets.clear()
    with api_rate_limiter._lock:
        api_rate_limiter._hits.clear()

    with TestClient(app) as test_client:
        test_client.cookies.set("cs2_session", "alice-token")
        test_client.headers["X-CSRF-Token"] = "csrf-alice-token"
        test_client.limiter = limiter
        yield test_client

    app.dependency_overrides.clear()
    reset_market_service(None)
    engine.dispose()


class TestAccessModel:
    def test_capabilities_is_public_and_carries_no_data(self, client, provider):
        response = client.get("/v1/market/capabilities")
        assert response.status_code == 200
        body = response.json()
        assert body["state"] == "active"
        assert body["storageMode"] == "memory"
        assert body["supportedCurrencies"] == ["EUR"]
        assert "items" not in body and "lastSyncAt" in body
        assert provider.calls == {"catalog": 0, "sales": 0}

    @pytest.mark.parametrize(
        "method,path",
        [
            ("GET", "/v1/market/catalog"),
            ("GET", "/v1/market/items/Glove%20Case"),
            ("GET", "/v1/market/items/Glove%20Case/sales"),
            ("POST", "/v1/market/prices/batch"),
        ],
    )
    def test_price_endpoints_require_a_session(self, client, method, path):
        client.cookies.clear()
        response = client.request(method, path, json={"keys": ["Glove Case"]} if method == "POST" else None)
        assert response.status_code == 401

    def test_authenticated_catalog(self, client, provider):
        response = client.get("/v1/market/catalog")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 2
        assert body["currency"] == "EUR"
        assert body["status"] == "fresh"
        assert body["items"][0]["suggestedPriceMinor"] is not None
        # Response headers come from the shared hardening middleware.
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert provider.calls["catalog"] == 1

    def test_search_and_pagination(self, client):
        assert client.get("/v1/market/catalog?search=doppler").json()["total"] == 1
        first_page = client.get("/v1/market/catalog?page=1&page_size=1").json()
        second_page = client.get("/v1/market/catalog?page=2&page_size=1").json()
        third_page = client.get("/v1/market/catalog?page=3&page_size=1").json()
        assert first_page["total"] == second_page["total"] == 2
        assert len(first_page["items"]) == 1 and len(second_page["items"]) == 1
        assert third_page["items"] == []
        assert first_page["items"][0]["skinKey"] != second_page["items"][0]["skinKey"]


class TestValidation:
    def _assert_error(self, response, status, code):
        assert response.status_code == status, response.text
        body = response.json()
        assert body["code"] == code
        assert isinstance(body["detail"], str)
        assert "retryAfter" in body

    def test_currency_is_validated_not_coerced(self, client, provider):
        self._assert_error(
            client.get("/v1/market/catalog?currency=XYZ"), 400, "unsupported_currency"
        )
        # A supported code that this deployment did not enable is rejected too.
        self._assert_error(
            client.get("/v1/market/catalog?currency=USD"), 400, "unsupported_currency"
        )
        assert provider.calls["catalog"] == 0

    @pytest.mark.parametrize(
        "query",
        ["page=0", "page=501", "page_size=0", "page_size=101", "search=" + "x" * 200],
    )
    def test_pagination_and_search_bounds(self, client, query):
        self._assert_error(client.get(f"/v1/market/catalog?{query}"), 400, "invalid_request")

    def test_skin_key_length_and_shape(self, client):
        self._assert_error(
            client.get("/v1/market/items/" + "a" * 500), 400, "invalid_skin_key"
        )
        self._assert_error(
            client.get("/v1/market/items/Weird%3A%3AName"), 400, "invalid_skin_key"
        )
        self._assert_error(
            client.get("/v1/market/items/Glove%20Case%3A%3A"), 400, "invalid_skin_key"
        )

    def test_batch_body_is_bounded(self, client, provider):
        too_many = {"keys": [f"Key {index}" for index in range(150)]}
        response = client.post("/v1/market/prices/batch", json=too_many)
        assert response.status_code == 422
        assert response.json()["code"] == "invalid_request"

        oversized = {"keys": [f"Key {index}" for index in range(100)]}
        payload = json.dumps({**oversized, "pad": "x" * 20000})
        response = client.post(
            "/v1/market/prices/batch",
            content=payload,
            headers={"Content-Type": "application/json", "X-CSRF-Token": "csrf-alice-token"},
        )
        assert response.status_code == 413
        assert response.json()["code"] == "payload_too_large"

    def test_batch_happy_path_and_validation(self, client):
        response = client.post(
            "/v1/market/prices/batch",
            json={"keys": ["Glove Case", "Glove Case"], "currency": "EUR"},
        )
        assert response.status_code == 200
        assert list(response.json()["items"]) == ["Glove Case"]

        invalid = client.post("/v1/market/prices/batch", json={"keys": ["bad::key::x"]})
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "invalid_request"

    def test_structural_validation_uses_the_typed_shape(self, client):
        response = client.get("/v1/market/catalog?page=not-a-number")
        assert response.status_code == 422
        assert response.json() == {
            "detail": "Invalid request parameters.",
            "code": "invalid_request",
            "retryAfter": None,
        }


class TestApplicationRateLimit:
    def test_per_identity_budget(self, client, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_api_rate_limit_per_minute", 2)
        assert client.get("/v1/market/catalog").status_code == 200
        assert client.get("/v1/market/catalog").status_code == 200
        third = client.get("/v1/market/catalog")
        assert third.status_code == 429
        assert third.json()["code"] == "api_rate_limited"
        assert int(third.headers["Retry-After"]) >= 1

        # A different account has its own budget.
        client.cookies.set("cs2_session", "bob-token")
        assert client.get("/v1/market/catalog").status_code == 200


class TestProviderStates:
    def test_disabled(self, client, monkeypatch, provider):
        monkeypatch.setattr(settings, "market_pricing_provider_enabled", False)
        response = client.get("/v1/market/catalog")
        assert response.status_code == 503
        assert response.json()["code"] == "provider_disabled"
        capabilities = client.get("/v1/market/capabilities").json()
        assert capabilities["state"] == "disabled" and capabilities["enabled"] is False
        assert provider.calls == {"catalog": 0, "sales": 0}

    def test_unauthorized(self, client, monkeypatch, provider):
        monkeypatch.setattr(settings, "market_pricing_provider_authorized", False)
        response = client.get("/v1/market/catalog")
        assert response.status_code == 503
        assert response.json()["code"] == "provider_unauthorized"
        assert provider.calls == {"catalog": 0, "sales": 0}

    def test_unknown_provider_name_can_never_be_active(self, client, monkeypatch):
        monkeypatch.setattr(settings, "market_pricing_provider", "totally-unknown")
        capabilities = client.get("/v1/market/capabilities").json()
        assert capabilities["state"] == "misconfigured"
        assert capabilities["enabled"] is False
        assert capabilities["provider"] == "none"
        response = client.get("/v1/market/catalog")
        assert response.status_code == 503
        assert response.json()["code"] == "provider_misconfigured"

    def test_provider_rate_limit_records_cooldown(self, client, provider):
        provider.error = MarketError(
            "provider_rate_limited", "limited", status_code=503, retry_after=400
        )
        response = client.get("/v1/market/catalog")
        assert response.status_code == 503
        assert response.json()["code"] == "provider_rate_limited"
        assert int(response.headers["Retry-After"]) >= 330
        assert client.limiter.cooldown_remaining() > 0

    def test_database_failure_maps_to_a_typed_error(self, client, provider):
        from app.services.pricing.limiter import MarketLimiterUnavailable

        class BrokenLimiter(MemoryMarketLimiter):
            def reserve(self, dataset, now=None):
                raise MarketLimiterUnavailable("down")

        from app.api.market import reset_market_service

        reset_market_service(PricingService(provider=provider, limiter=BrokenLimiter()))
        response = client.get("/v1/market/catalog")
        assert response.status_code == 503
        assert response.json()["code"] == "limiter_unavailable"


class TestVariantHandling:
    def test_generic_doppler_is_ambiguous_and_variant_is_quoted(self, client):
        generic = client.get("/v1/market/items/★ Talon Knife | Doppler (Minimal Wear)")
        assert generic.status_code == 200
        body = generic.json()
        assert body["status"] == "unavailable"
        assert body["variantAmbiguous"] is True

        variant = client.get(
            "/v1/market/items/★ Talon Knife | Doppler (Minimal Wear)::phase-2"
        )
        assert variant.status_code == 200
        assert variant.json()["suggestedPriceMinor"] == 231087
        assert variant.json()["variant"] == "Phase 2"

    def test_sales_history_is_marked_aggregated(self, client):
        response = client.get("/v1/market/items/Glove Case/sales")
        assert response.status_code == 200
        body = response.json()
        assert body["isAggregatedOnly"] is True
        assert body["last24Hours"]["medianMinor"] == 596


class TestFailClosedDefaults:
    def test_both_providers_are_disabled_by_default(self, monkeypatch):
        for name in (
            "MARKET_PRICING_PROVIDER_ENABLED",
            "MARKET_PRICING_PROVIDER_AUTHORIZED",
            "STEAM_INVENTORY_PROVIDER_ENABLED",
            "STEAM_INVENTORY_PROVIDER_AUTHORIZED",
        ):
            monkeypatch.delenv(name, raising=False)
        fresh = Settings(_env_file=None)
        assert fresh.market_pricing_provider_enabled is False
        assert fresh.market_pricing_provider_authorized is False
        assert fresh.steam_inventory_provider_enabled is False
        assert fresh.steam_inventory_provider_authorized is False
        assert fresh.market_pricing_provider_state() == "disabled"
        assert fresh.inventory_provider_state() == "disabled"
        # Documented provider limits cannot be raised by configuration.
        assert fresh.market_pricing_max_requests_per_window <= 8
        assert fresh.market_pricing_window_seconds >= 300
        assert fresh.market_pricing_catalog_refresh_seconds >= 300
        assert fresh.market_pricing_sales_refresh_seconds >= 300

    def test_currency_allowlist_defaults_to_eur_only(self):
        assert Settings(_env_file=None).market_pricing_allowed_currencies() == frozenset({"EUR"})

    def test_settings_reject_limits_above_the_documented_quota(self, monkeypatch):
        monkeypatch.setenv("MARKET_PRICING_MAX_REQUESTS_PER_WINDOW", "50")
        monkeypatch.setenv("MARKET_PRICING_WINDOW_SECONDS", "30")
        with pytest.raises(Exception):
            Settings(_env_file=None)
