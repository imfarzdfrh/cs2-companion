"""Pricing service orchestrator — decoupled from Steam Inventory."""

import asyncio

from app.core.config import settings
from app.services.pricing.cache import SnapshotCache
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import split_skin_key
from app.services.pricing.limiter import MarketLimiterUnavailable
from app.services.pricing.money import SUPPORTED_CURRENCIES, normalize_currency
from app.services.pricing.providers.base import CatalogSnapshot, MarketProvider, SalesSnapshot
from app.services.pricing.providers.disabled import DisabledMarketProvider
from app.services.pricing.schemas import (
    BatchPriceResponse,
    MarketCapabilities,
    MarketCatalogResponse,
    MarketPricePoint,
    SalesHistoryResponse,
)


def _unavailable_point(
    key: str,
    provider: str,
    currency: str,
    *,
    status: str = "unavailable",
    variant_ambiguous: bool = False,
) -> MarketPricePoint:
    name, variant = split_skin_key(key)
    return MarketPricePoint(
        skinKey=key,
        marketHashName=name,
        variant=variant,
        variantAmbiguous=variant_ambiguous,
        provider=provider,
        currency=currency,
        status=status,  # type: ignore[arg-type]
    )


class PricingService:
    def __init__(
        self,
        provider: MarketProvider | None = None,
        limiter=None,
        *,
        refresh_interval_seconds: int = 330,
        default_currency: str = "EUR",
    ) -> None:
        self._provider: MarketProvider = provider or DisabledMarketProvider()
        self._limiter = limiter
        self._refresh_interval = refresh_interval_seconds
        self._default_currency = normalize_currency(default_currency)
        self._catalog_cache: SnapshotCache[CatalogSnapshot] = SnapshotCache(
            ttl_seconds=float(refresh_interval_seconds)
        )
        self._sales_cache: SnapshotCache[SalesSnapshot] = SnapshotCache(
            ttl_seconds=float(refresh_interval_seconds)
        )

    def provider_state(self) -> str:
        return settings.market_pricing_provider_state()

    def capabilities(self) -> MarketCapabilities:
        state = self.provider_state()
        snap = self._catalog_cache.get(self._default_currency)
        return MarketCapabilities(
            provider=self._provider.name,
            state=state,  # type: ignore[arg-type]
            enabled=state == "active",
            defaultCurrency=self._default_currency,
            supportedCurrencies=sorted(SUPPORTED_CURRENCIES),
            refreshIntervalSeconds=self._refresh_interval,
            lastSyncAt=snap.data.fetched_at if snap else None,
            itemCount=len(snap.data.items) if snap else 0,
            note=(
                "Market pricing provider is disabled by default. "
                "Live requests require explicit owner authorization."
                if state != "active"
                else "Using official Skinport REST API bulk snapshots."
            ),
        )

    def _require_active(self) -> None:
        state = self.provider_state()
        if state != "active":
            raise MarketError(
                "provider_disabled",
                f"Market pricing provider is not active ({state}).",
                status_code=503,
            )

    async def _reserve_and_call(self, loader):
        if self._limiter is not None:
            try:
                res = await asyncio.to_thread(self._limiter.reserve, self._provider.name)
            except MarketLimiterUnavailable as exc:
                raise MarketError(
                    "limiter_unavailable",
                    str(exc),
                    status_code=503,
                ) from exc
            if not res.allowed:
                raise MarketError(
                    "provider_rate_limited",
                    f"Market provider rate limited ({res.reason}).",
                    status_code=503,
                    retry_after=res.retry_after,
                )
        try:
            return await loader()
        except MarketError as exc:
            if exc.code == "provider_rate_limited" and exc.retry_after and self._limiter is not None:
                try:
                    await asyncio.to_thread(
                        self._limiter.start_cooldown,
                        self._provider.name,
                        float(exc.retry_after),
                    )
                except MarketLimiterUnavailable:
                    pass
            raise

    async def get_catalog(
        self,
        *,
        currency: str = "EUR",
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
    ) -> MarketCatalogResponse:
        self._require_active()
        ccy = normalize_currency(currency, self._default_currency)
        snap, stale = await self._catalog_cache.get_or_refresh(
            ccy,
            lambda: self._reserve_and_call(lambda: self._provider.fetch_catalog(ccy)),
        )
        entries = list(snap.items.values())
        if search:
            q = search.strip().lower()
            entries = [item for item in entries if q in item.skinKey.lower()]
        entries.sort(key=lambda i: i.skinKey)
        total = len(entries)
        start = (page - 1) * page_size
        page_items = entries[start : start + page_size]
        status = "stale" if stale else "fresh"
        if stale:
            page_items = [item.model_copy(update={"status": "stale"}) for item in page_items]
        return MarketCatalogResponse(
            provider=snap.provider,
            currency=ccy,
            status=status,
            page=page,
            pageSize=page_size,
            total=total,
            lastSyncAt=snap.fetched_at,
            items=page_items,
        )

    def _resolve_item(
        self,
        key: str,
        snap: CatalogSnapshot,
        ccy: str,
        stale: bool,
    ) -> MarketPricePoint:
        exact = snap.items.get(key)
        if exact is not None:
            return exact.model_copy(update={"status": "stale"}) if stale else exact

        name, variant = split_skin_key(key)
        if variant is None:
            # Never silently substitute a variant price for a bare name when
            # multiple variants exist (e.g. Doppler phases).
            prefix = f"{name}::"
            has_variants = any(k.startswith(prefix) for k in snap.items)
            if has_variants:
                return _unavailable_point(
                    key, snap.provider, ccy, status="unavailable", variant_ambiguous=True
                )

        return _unavailable_point(key, snap.provider, ccy, status="unavailable")

    async def get_item_price(self, skin_key: str, *, currency: str = "EUR") -> MarketPricePoint:
        self._require_active()
        ccy = normalize_currency(currency, self._default_currency)
        snap, stale = await self._catalog_cache.get_or_refresh(
            ccy,
            lambda: self._reserve_and_call(lambda: self._provider.fetch_catalog(ccy)),
        )
        return self._resolve_item(skin_key, snap, ccy, stale)

    async def get_batch_prices(
        self,
        keys: list[str],
        *,
        currency: str = "EUR",
    ) -> BatchPriceResponse:
        self._require_active()
        ccy = normalize_currency(currency, self._default_currency)
        snap, stale = await self._catalog_cache.get_or_refresh(
            ccy,
            lambda: self._reserve_and_call(lambda: self._provider.fetch_catalog(ccy)),
        )
        resolved = {key: self._resolve_item(key, snap, ccy, stale) for key in keys}
        return BatchPriceResponse(
            provider=snap.provider,
            currency=ccy,
            status="stale" if stale else "fresh",
            lastSyncAt=snap.fetched_at,
            items=resolved,
        )

    async def get_sales_history(
        self,
        skin_key: str,
        *,
        currency: str = "EUR",
    ) -> SalesHistoryResponse:
        self._require_active()
        ccy = normalize_currency(currency, self._default_currency)
        snap, stale = await self._sales_cache.get_or_refresh(
            ccy,
            lambda: self._reserve_and_call(lambda: self._provider.fetch_sales_history(ccy)),
        )
        exact = snap.items.get(skin_key)
        if exact is not None:
            return exact.model_copy(update={"status": "stale"}) if stale else exact
        name, variant = split_skin_key(skin_key)
        return SalesHistoryResponse(
            skinKey=skin_key,
            marketHashName=name,
            variant=variant,
            provider=snap.provider,
            currency=ccy,
            status="unavailable",
            isAggregatedOnly=True,
        )
