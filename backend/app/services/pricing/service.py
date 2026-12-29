"""Pricing service orchestrator — decoupled from Steam Inventory.

Phase 03.1.1 hardening:

- **Per-dataset refresh.** Catalog (``/v1/items``) and sales history
  (``/v1/sales/history``) have their own cache, freshness window and pacing
  slot. One global ``next_refresh_at`` used to let a catalog refresh block
  sales history for a whole interval.
- **Safety re-checks before the request.** Authorization and cooldown are
  re-read immediately before calling upstream, not only when the request
  started.
- **Fail closed on limiter failure.** A cooldown that cannot be persisted
  raises instead of being swallowed (a lost cooldown used to mean the next
  request walked straight back into an active provider block).
- **Currency policy.** Only currencies enabled by configuration are resolved,
  and anything else is rejected explicitly — no silent coercion to the
  default, because that mislabels every price returned.
- **No cross-variant substitution.** A bare Doppler family key returns the
  generic quote only when one actually exists, flagged ``variantAmbiguous``;
  a variant quote is never invented from a generic one (or vice versa).
- **Memory only.** Snapshots live in this process. No provider data is written
  to the database in this phase (see docs/PHASE03_1_MARKET_PRICING.md).

Phase 03.1.2 release gate:

- The authorization gate is re-checked **after** a refresh completes and
  before cached data is handed back, so revoking authorization stops an
  in-flight refresh from delivering its snapshot.
- The pre-send cooldown check is **authoritative** (reads the shared store),
  so a cooldown recorded by another replica after our reservation still stops
  the request. A store it cannot read means the request is not sent.
- ``limiter_mode`` reports whether the shared quota is persistent; the
  service factory refuses to run an active provider on a process-local
  limiter.
"""

import asyncio
import importlib.util
import time
from collections.abc import Callable

from app.core.config import settings
from app.services.pricing.cache import SnapshotCache
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import (
    MAX_SKIN_KEY_LENGTH,
    is_valid_skin_key,
    split_skin_key,
)
from app.services.pricing.limiter import (
    DATASETS,
    DbMarketLimiter,
    MarketLimiterUnavailable,
    Reservation,
)
from app.services.pricing.money import parse_currency
from app.services.pricing.providers.base import (
    CatalogSnapshot,
    MarketProvider,
    SalesSnapshot,
)
from app.services.pricing.providers.cs2cap import CS2CapProvider, PREVIEW_REFRESH_SECONDS
from app.services.pricing.providers.disabled import DisabledMarketProvider
from app.services.pricing.providers.skinport import SkinportProvider
from app.services.pricing.schemas import (
    BatchPriceResponse,
    MarketCapabilities,
    MarketCatalogResponse,
    MarketPricePoint,
    SalesHistoryResponse,
)


def _decoder_available() -> bool:
    try:
        return importlib.util.find_spec("brotli") is not None
    except (ImportError, ValueError):  # pragma: no cover - defensive
        return False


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


def default_provider_resolver(provider_name: str) -> MarketProvider:
    """Build the provider this configuration asks for (disabled otherwise)."""
    if settings.market_pricing_provider_state() != "active":
        return DisabledMarketProvider()
    if provider_name == "cs2cap":
        return CS2CapProvider(api_key=settings.cs2cap_api_key, artwork_authorized=settings.cs2cap_artwork_authorized, timeout_seconds=settings.market_pricing_timeout_seconds)
    if provider_name != "skinport":  # pragma: no cover - gate already rejects
        return DisabledMarketProvider()
    return SkinportProvider(
        client_id=settings.skinport_client_id,
        client_secret=settings.skinport_client_secret,
        timeout_seconds=settings.market_pricing_timeout_seconds,
        max_compressed_bytes=settings.market_pricing_max_compressed_bytes,
        max_decompressed_bytes=settings.market_pricing_max_decompressed_bytes,
        max_items=settings.market_pricing_max_items,
    )


class PricingService:
    def __init__(
        self,
        provider: MarketProvider | None = None,
        limiter=None,
        *,
        provider_resolver=None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fixed_provider = provider
        self._resolver = provider_resolver or default_provider_resolver
        self._provider_cache: tuple[str, MarketProvider] | None = None
        self._limiter = limiter
        self._clock = clock
        self._catalog_cache: SnapshotCache[CatalogSnapshot] = SnapshotCache(
            ttl_seconds=float(self.catalog_refresh_seconds),
            max_stale_seconds=float(self.max_stale_seconds),
            max_entries=self.cache_max_entries,
            max_concurrent_refreshes=self.max_refresh_concurrency,
        )
        self._sales_cache: SnapshotCache[SalesSnapshot] = SnapshotCache(
            ttl_seconds=float(self.sales_refresh_seconds),
            max_stale_seconds=float(self.max_stale_seconds),
            max_entries=self.cache_max_entries,
            max_concurrent_refreshes=self.max_refresh_concurrency,
        )

    # -- configuration (read live, so tests/monkeypatched settings apply) --
    @property
    def catalog_refresh_seconds(self) -> int:
        configured = settings.market_pricing_catalog_refresh_seconds
        return max(configured, PREVIEW_REFRESH_SECONDS) if self.configured_provider_name() == "cs2cap" else configured

    @property
    def sales_refresh_seconds(self) -> int:
        return settings.market_pricing_sales_refresh_seconds

    @property
    def max_stale_seconds(self) -> int:
        configured = settings.market_pricing_cache_max_stale_seconds
        return max(configured, self.catalog_refresh_seconds) if self.configured_provider_name() == "cs2cap" else configured

    @property
    def cache_max_entries(self) -> int:
        return settings.market_pricing_cache_max_entries

    @property
    def max_refresh_concurrency(self) -> int:
        return settings.market_pricing_max_refresh_concurrency

    @property
    def max_batch_keys(self) -> int:
        return settings.market_pricing_max_batch_keys

    @property
    def default_currency(self) -> str:
        default = (settings.market_pricing_default_currency or "EUR").strip().upper()
        return default if default in settings.market_pricing_allowed_currencies() else "EUR"

    # -- state ------------------------------------------------------------
    @property
    def limiter_mode(self) -> str:
        """``persistent`` when the shared provider quota lives in the DB."""
        return "persistent" if self._limiter_blocks() else "memory"

    def provider_state(self) -> str:
        return settings.market_pricing_provider_state()

    def configured_provider_name(self) -> str:
        name = (settings.market_pricing_provider or "").strip().lower()
        return name if name in {"skinport", "cs2cap"} else "none"

    def _provider(self) -> MarketProvider:
        if self._fixed_provider is not None:
            return self._fixed_provider
        name = self.configured_provider_name()
        if self._provider_cache is None or self._provider_cache[0] != name:
            provider = self._resolver(name)
            if isinstance(provider, CS2CapProvider):
                async def before_send():
                    self._require_active()
                    if (
                        self.configured_provider_name() != name
                        or settings.cs2cap_api_key != provider.api_key
                        or settings.cs2cap_artwork_authorized != provider.artwork_authorized
                    ):
                        raise MarketError("provider_disabled", "Provider configuration changed.", status_code=503)
                    remaining = await self._cooldown_remaining(refresh=True)
                    if remaining:
                        raise MarketError("provider_rate_limited", "Provider cooling down.", status_code=503, retry_after=remaining)
                provider.before_send = before_send
            self._provider_cache = (name, provider)
        return self._provider_cache[1]

    def _require_active(self) -> None:
        state = self.provider_state()
        if state == "active":
            return
        if state == "misconfigured":
            raise MarketError(
                "provider_misconfigured",
                "MARKET_PRICING_PROVIDER does not name an implemented provider.",
                status_code=503,
            )
        if state == "unauthorized":
            raise MarketError(
                "provider_unauthorized",
                "Market pricing provider is enabled but not authorized by the owner.",
                status_code=503,
            )
        raise MarketError(
            "provider_disabled",
            "Market pricing provider is disabled.",
            status_code=503,
        )

    def resolve_currency(self, currency: str | None) -> str:
        """Strict client currency validation (400 on anything unsupported)."""
        return parse_currency(
            currency,
            allowed=settings.market_pricing_allowed_currencies(),
            default=self.default_currency,
        )

    def validate_skin_key(self, skin_key: str) -> str:
        key = skin_key.strip()
        limit = min(int(settings.market_pricing_max_key_length), MAX_SKIN_KEY_LENGTH)
        if len(key) > limit:
            raise MarketError(
                "invalid_skin_key",
                f"Skin key exceeds {limit} characters.",
                status_code=400,
            )
        if not is_valid_skin_key(key):
            raise MarketError("invalid_skin_key", "Malformed skin key.", status_code=400)
        return key

    def capabilities(self) -> MarketCapabilities:
        state = self.provider_state()
        catalog = self._catalog_cache.get(f"catalog:{self.default_currency}")
        sales = self._sales_cache.get(f"sales:{self.default_currency}")
        return MarketCapabilities(
            provider=self.configured_provider_name(),
            state=state,  # type: ignore[arg-type]
            enabled=state == "active",
            defaultCurrency=self.default_currency,
            supportedCurrencies=sorted(settings.market_pricing_allowed_currencies()),
            catalogRefreshSeconds=self.catalog_refresh_seconds,
            salesRefreshSeconds=self.sales_refresh_seconds,
            maxStaleSeconds=self.max_stale_seconds,
            lastSyncAt=catalog.data.fetched_at if catalog else None,
            itemCount=len(catalog.data) if catalog else 0,
            lastSalesSyncAt=sales.data.fetched_at if sales else None,
            salesItemCount=len(sales.data) if sales else 0,
            storageMode="memory",
            limiterMode=self.limiter_mode,  # type: ignore[arg-type]
            decoderAvailable=self.configured_provider_name() == "cs2cap" or _decoder_available(),
            note=self._capabilities_note(state),
        )

    def _capabilities_note(self, state: str) -> str:
        if state == "active":
            if self.configured_provider_name() == "cs2cap":
                return "Private Steam listing preview via CS2Cap; up to 300 results, refreshed no more than every 4 hours. No Steam sales aggregates."
            return (
                "Using documented Skinport REST endpoints (bulk snapshots, "
                "memory cache, persistent provider limiter)."
            )
        problem = settings.market_pricing_configuration_problem()
        if state == "misconfigured" and problem == "multi_currency":
            currencies = ", ".join(sorted(settings.market_pricing_allowed_currencies()))
            return (
                "Misconfigured: this release supports a single currency only "
                f"currency (got {currencies}). Multi-currency pacing under the "
                "shared provider quota is not implemented, so no request is sent."
            )
        if state == "misconfigured" and problem == "cs2cap_preview_credentials":
            return "CS2Cap requires a local API key, owner Steam ID and explicit private-preview configuration."
        if state == "misconfigured":
            return (
                "Misconfigured: MARKET_PRICING_PROVIDER does not name an "
                "implemented provider (skinport or cs2cap). No request is sent."
            )
        if state == "unauthorized":
            return (
                "Provider enabled but not authorized by the owner. No request is sent."
            )
        return (
            "Market pricing provider is disabled by default. Live requests "
            "require explicit owner authorization."
        )

    # -- limiter plumbing (never block the event loop) --------------------
    def _limiter_blocks(self) -> bool:
        return isinstance(self._limiter, DbMarketLimiter)

    async def _limiter_call(self, method, *args):
        if self._limiter is None:
            return None
        if self._limiter_blocks():
            return await asyncio.to_thread(method, *args)
        return method(*args)

    async def _reserve(self, dataset: str) -> Reservation:
        if self._limiter is None:
            return Reservation(True)
        try:
            reservation = await self._limiter_call(self._limiter.reserve, dataset)
        except MarketLimiterUnavailable as exc:
            raise MarketError(
                "limiter_unavailable",
                "Market provider limiter is unavailable; request not sent.",
                status_code=503,
            ) from exc
        if reservation is None or reservation.allowed:
            return reservation or Reservation(True)
        if reservation.reason == "pacing":
            raise MarketError(
                "provider_pacing",
                "This dataset was refreshed recently; try again later.",
                status_code=503,
                retry_after=reservation.retry_after or None,
            )
        raise MarketError(
            "provider_rate_limited",
            f"Market provider quota is unavailable ({reservation.reason}).",
            status_code=503,
            retry_after=reservation.retry_after or None,
        )

    async def _cooldown_remaining(self, *, refresh: bool = False) -> int:
        """Remaining cooldown.

        ``refresh=True`` asks the shared store (authoritative) instead of the
        process-local advisory cache. If the store cannot be read the request
        is not sent — an unreadable cooldown is not the same as "no cooldown".
        """
        if self._limiter is None:
            return 0
        try:
            if self._limiter_blocks():
                remaining = await asyncio.to_thread(
                    self._limiter.cooldown_remaining, None, refresh=refresh
                )
            else:
                remaining = self._limiter.cooldown_remaining(refresh=refresh)
        except MarketLimiterUnavailable as exc:
            raise MarketError(
                "limiter_unavailable",
                "Provider cooldown state could not be read; request not sent.",
                status_code=503,
            ) from exc
        return int(remaining or 0)

    async def _start_cooldown(self, seconds: int | float | None) -> None:
        if self._limiter is None:
            return
        try:
            await self._limiter_call(self._limiter.start_cooldown, float(seconds or 0))
        except MarketLimiterUnavailable as exc:
            # Fail closed: without a recorded cooldown the next request would
            # walk straight back into an active provider block.
            raise MarketError(
                "limiter_unavailable",
                "Provider cooldown could not be recorded; request abandoned.",
                status_code=503,
            ) from exc

    async def _note_success(self) -> None:
        if self._limiter is None:
            return
        try:
            await self._limiter_call(self._limiter.note_success)
        except MarketLimiterUnavailable:
            # Best effort: a missed strike reset only lengthens a future
            # cooldown (the safe direction) and must not fail this fetch.
            pass

    # -- fetching ---------------------------------------------------------
    async def _refresh(self, dataset: str, currency: str):
        if dataset not in DATASETS:  # pragma: no cover - internal guard
            raise ValueError(f"unknown dataset {dataset!r}")
        provider = self._provider()
        await self._reserve(dataset)
        # Re-check authorization and cooldown immediately before upstream,
        # not only when this request began.
        self._require_active()
        remaining = await self._cooldown_remaining(refresh=True)
        if remaining > 0:
            raise MarketError(
                "provider_rate_limited",
                "Market provider is cooling down after a rate limit.",
                status_code=503,
                retry_after=remaining,
            )
        try:
            if dataset == "catalog":
                snapshot = await provider.fetch_catalog(currency)
            else:
                snapshot = await provider.fetch_sales_history(currency)
        except MarketError as exc:
            if exc.code == "provider_rate_limited":
                await self._start_cooldown(exc.retry_after)
            raise
        await self._note_success()
        if snapshot.currency != currency:  # pragma: no cover - provider guard
            raise MarketError(
                "provider_currency_mismatch",
                "Provider returned a snapshot in a different currency.",
                status_code=502,
            )
        return snapshot

    async def _snapshot(self, dataset: str, currency: str):
        self._require_active()
        cache = self._catalog_cache if dataset == "catalog" else self._sales_cache
        key = f"{dataset}:{currency}"

        def _validate(snapshot) -> bool:
            return (
                snapshot is not None
                and snapshot.currency == currency
                and len(snapshot) > 0
            )

        data, stale = await cache.get_or_refresh(
            key,
            lambda: self._refresh(dataset, currency),
            validate=_validate,
        )
        # The provider may have been disabled or de-authorized while the
        # shared refresh was in flight (or since the snapshot was cached).
        # Serving it now would deliver provider data without authorization.
        self._require_active()
        if data.provider == "cs2cap" and self.configured_provider_name() != "cs2cap":
            raise MarketError("provider_disabled", "Provider configuration changed.", status_code=503)
        return data, stale

    # -- queries ----------------------------------------------------------
    async def get_catalog(
        self,
        *,
        currency: str | None = None,
        page: int = 1,
        page_size: int = 50,
        search: str | None = None,
    ) -> MarketCatalogResponse:
        ccy = self.resolve_currency(currency)
        snapshot, stale = await self._snapshot("catalog", ccy)

        if search and search.strip():
            needle = search.strip().lower()
            indexes = [
                index
                for index, lower in enumerate(snapshot.ordered_lower)
                if needle in lower
            ]
        else:
            indexes = range(len(snapshot.ordered))

        total = len(indexes)
        start = (page - 1) * page_size
        selected = [snapshot.ordered[index] for index in indexes[start : start + page_size]]
        if snapshot.provider == "cs2cap" and not settings.cs2cap_artwork_authorized:
            selected = [item.model_copy(update={"imageUrl": None, "rarityColor": None}) for item in selected]
        if stale:
            selected = [item.model_copy(update={"status": "stale"}) for item in selected]
        return MarketCatalogResponse(
            provider=snapshot.provider,
            currency=ccy,
            status="stale" if stale else "fresh",
            page=page,
            pageSize=page_size,
            total=total,
            lastSyncAt=snapshot.fetched_at,
            items=selected,
        )

    def _resolve_item(
        self,
        key: str,
        snapshot: CatalogSnapshot,
        ccy: str,
        stale: bool,
    ) -> MarketPricePoint:
        exact = snapshot.items.get(key)
        name, variant = split_skin_key(key)
        if exact is not None:
            updates: dict = {}
            if snapshot.provider == "cs2cap" and not settings.cs2cap_artwork_authorized:
                updates.update(imageUrl=None, rarityColor=None)
            if stale:
                updates["status"] = "stale"
            if variant is None and snapshot.has_variants(name):
                # The provider also lists phase/gem-specific rows; a generic
                # row (if it exists at all) is not a specific variant's price.
                updates["variantAmbiguous"] = True
            return exact.model_copy(update=updates) if updates else exact
        if variant is None and snapshot.has_variants(name):
            return _unavailable_point(
                key, snapshot.provider, ccy, variant_ambiguous=True
            )
        return _unavailable_point(key, snapshot.provider, ccy)

    async def get_item_price(
        self, skin_key: str, *, currency: str | None = None
    ) -> MarketPricePoint:
        key = self.validate_skin_key(skin_key)
        ccy = self.resolve_currency(currency)
        snapshot, stale = await self._snapshot("catalog", ccy)
        return self._resolve_item(key, snapshot, ccy, stale)

    async def get_batch_prices(
        self, keys: list[str], *, currency: str | None = None
    ) -> BatchPriceResponse:
        if len(keys) > self.max_batch_keys:
            raise MarketError(
                "invalid_request",
                f"At most {self.max_batch_keys} keys may be looked up at once.",
                status_code=400,
            )
        validated: list[str] = []
        for key in keys:
            canonical = self.validate_skin_key(key)
            if canonical not in validated:
                validated.append(canonical)
        ccy = self.resolve_currency(currency)
        snapshot, stale = await self._snapshot("catalog", ccy)
        resolved = {
            key: self._resolve_item(key, snapshot, ccy, stale) for key in validated
        }
        return BatchPriceResponse(
            provider=snapshot.provider,
            currency=ccy,
            status="stale" if stale else "fresh",
            lastSyncAt=snapshot.fetched_at,
            items=resolved,
        )

    async def get_sales_history(
        self, skin_key: str, *, currency: str | None = None
    ) -> SalesHistoryResponse:
        key = self.validate_skin_key(skin_key)
        ccy = self.resolve_currency(currency)
        if self.configured_provider_name() == "cs2cap":
            self._require_active()
            name, variant = split_skin_key(key)
            return SalesHistoryResponse(skinKey=key, marketHashName=name, variant=variant,
                                        provider="cs2cap", currency=ccy, status="unavailable")
        snapshot, stale = await self._snapshot("sales", ccy)
        exact = snapshot.items.get(key)
        name, variant = split_skin_key(key)
        if exact is not None:
            updates: dict = {}
            if stale:
                updates["status"] = "stale"
            if variant is None and snapshot.has_variants(name):
                updates["variantAmbiguous"] = True
            return exact.model_copy(update=updates) if updates else exact
        return SalesHistoryResponse(
            skinKey=key,
            marketHashName=name,
            variant=variant,
            variantAmbiguous=bool(variant is None and snapshot.has_variants(name)),
            provider=snapshot.provider,
            currency=ccy,
            status="unavailable",
            isAggregatedOnly=True,
        )
