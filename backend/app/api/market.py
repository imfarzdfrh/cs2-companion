"""Market data & pricing endpoints under /v1/market/.

Access model (decided and documented in Phase 03.1.1):

- ``GET /v1/market/capabilities`` is **public**, like ``/v1/capabilities``: it
  reports provider state, currencies and refresh policy and contains no market
  data and no secrets, so the app shell can render an honest "market data is
  disabled" state before sign-in.
- Every price/sales endpoint requires an authenticated Steam session. Prices
  are provider data paid for by one shared upstream budget; serving them
  anonymously would let any internet client spend it.

Fail-closed: all provider-backed routes return a typed 503
(``provider_disabled`` / ``provider_unauthorized`` / ``provider_misconfigured``)
until the deployment owner sets both market flags. Errors use one shape
(``detail``, ``code``, ``retryAfter``) for every failure mode.
"""

import threading
import time
from collections import deque

from fastapi import APIRouter, Depends, Query, Request

from app.api.security import current_user
from app.core.config import settings
from app.models.database import User
from app.services.pricing.errors import MarketError
from app.services.pricing.limiter import DbMarketLimiter, MemoryMarketLimiter
from app.services.pricing.schemas import (
    BatchPriceRequest,
    BatchPriceResponse,
    MarketCapabilities,
    MarketCatalogResponse,
    MarketErrorResponse,
    MarketPricePoint,
    SalesHistoryResponse,
)
from app.services.pricing.service import PricingService

router = APIRouter(prefix="/v1/market", tags=["market"])

MAX_PAGE = 500
MAX_PAGE_SIZE = 100
MAX_SEARCH_LENGTH = 120
MAX_CURRENCY_LENGTH = 8

_ERROR_RESPONSES = {
    400: {"model": MarketErrorResponse},
    401: {"description": "Sign in with Steam"},
    413: {"model": MarketErrorResponse},
    429: {"model": MarketErrorResponse},
    502: {"model": MarketErrorResponse},
    503: {"model": MarketErrorResponse},
}


class MarketApiRateLimiter:
    """Process-local per-identity budget for the market routes.

    This is a second, tighter layer in front of the shared provider quota: the
    provider budget protects Skinport, this protects one account from
    exhausting the shared cache/refresh path. It is intentionally in-memory
    and therefore per process (documented limit), like the existing global
    request guard.
    """

    def __init__(self, limit_per_minute: int = 120, window_seconds: float = 60.0) -> None:
        self._limit = max(1, int(limit_per_minute))
        self._window = float(window_seconds)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def hit(self, identity: str, now: float | None = None) -> int | None:
        """Record a request. Returns ``retry_after`` seconds when over budget."""
        limit = max(1, int(settings.market_pricing_api_rate_limit_per_minute))
        moment = time.monotonic() if now is None else float(now)
        with self._lock:
            if len(self._hits) > 20000:
                self._hits.clear()
            bucket = self._hits.setdefault(identity, deque())
            cutoff = moment - self._window
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return max(1, int(bucket[0] + self._window - moment) or 1)
            bucket.append(moment)
            return None


api_rate_limiter = MarketApiRateLimiter()


def market_access(user: User = Depends(current_user)) -> User:
    """Authenticated access plus the market-specific per-identity budget."""
    retry_after = api_rate_limiter.hit(f"user:{user.id}")
    if retry_after is not None:
        raise MarketError(
            "api_rate_limited",
            "Too many market requests. Try again in a moment.",
            status_code=429,
            retry_after=retry_after,
        )
    return user


_service: PricingService | None = None
_service_lock = threading.Lock()


def _build_service() -> PricingService:
    state = settings.market_pricing_provider_state()
    provider_name = (settings.market_pricing_provider or "").strip().lower()
    if state == "active":
        limiter = DbMarketLimiter(
            settings.database_url,
            provider=provider_name,
            max_per_window=settings.market_pricing_max_requests_per_window,
            window_seconds=settings.market_pricing_window_seconds,
            catalog_refresh_seconds=settings.market_pricing_catalog_refresh_seconds,
            sales_refresh_seconds=settings.market_pricing_sales_refresh_seconds,
        )
    else:
        # Disabled/unauthorized/misconfigured: no database work is needed
        # because no upstream request can happen.
        limiter = MemoryMarketLimiter(
            provider=provider_name or "none",
            max_per_window=settings.market_pricing_max_requests_per_window,
            window_seconds=settings.market_pricing_window_seconds,
            catalog_refresh_seconds=settings.market_pricing_catalog_refresh_seconds,
            sales_refresh_seconds=settings.market_pricing_sales_refresh_seconds,
        )
    return PricingService(limiter=limiter)


def get_market_service() -> PricingService:
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = _build_service()
    return _service


def reset_market_service(service: PricingService | None = None) -> None:
    """Test hook: install a specific service (or force a rebuild)."""
    global _service
    with _service_lock:
        _service = service


def _validate_paging(page: int, page_size: int, search: str | None) -> None:
    if page < 1 or page > MAX_PAGE:
        raise MarketError(
            "invalid_request", f"page must be between 1 and {MAX_PAGE}.", status_code=400
        )
    if page_size < 1 or page_size > MAX_PAGE_SIZE:
        raise MarketError(
            "invalid_request",
            f"page_size must be between 1 and {MAX_PAGE_SIZE}.",
            status_code=400,
        )
    if search is not None and len(search) > MAX_SEARCH_LENGTH:
        raise MarketError(
            "invalid_request",
            f"search must be at most {MAX_SEARCH_LENGTH} characters.",
            status_code=400,
        )


def _validate_currency_shape(currency: str | None) -> None:
    if currency is not None and len(currency) > MAX_CURRENCY_LENGTH:
        raise MarketError("unsupported_currency", "Malformed currency code.", status_code=400)


@router.get("/capabilities", response_model=MarketCapabilities)
def market_capabilities(service: PricingService = Depends(get_market_service)):
    """Public: provider state, enabled currencies and refresh policy only."""
    return service.capabilities()


@router.get(
    "/catalog",
    response_model=MarketCatalogResponse,
    responses=_ERROR_RESPONSES,
)
async def market_catalog(
    _user: User = Depends(market_access),
    service: PricingService = Depends(get_market_service),
    currency: str | None = Query(None, description="ISO currency code (default EUR)."),
    page: int = Query(1, description="1-based page number."),
    page_size: int = Query(50, description="Items per page (max 100)."),
    search: str | None = Query(None, description="Case-insensitive substring of the skin key."),
):
    _validate_currency_shape(currency)
    _validate_paging(page, page_size, search)
    return await service.get_catalog(
        currency=currency, page=page, page_size=page_size, search=search
    )


@router.get(
    "/items/{skin_key:path}/sales",
    response_model=SalesHistoryResponse,
    responses=_ERROR_RESPONSES,
)
async def market_item_sales(
    skin_key: str,
    _user: User = Depends(market_access),
    service: PricingService = Depends(get_market_service),
    currency: str | None = Query(None, description="ISO currency code (default EUR)."),
):
    _validate_currency_shape(currency)
    return await service.get_sales_history(skin_key, currency=currency)


@router.get(
    "/items/{skin_key:path}",
    response_model=MarketPricePoint,
    responses=_ERROR_RESPONSES,
)
async def market_item_price(
    skin_key: str,
    _user: User = Depends(market_access),
    service: PricingService = Depends(get_market_service),
    currency: str | None = Query(None, description="ISO currency code (default EUR)."),
):
    _validate_currency_shape(currency)
    return await service.get_item_price(skin_key, currency=currency)


@router.post(
    "/prices/batch",
    response_model=BatchPriceResponse,
    responses=_ERROR_RESPONSES,
)
async def market_batch_prices(
    payload: BatchPriceRequest,
    request: Request,
    _user: User = Depends(market_access),
    service: PricingService = Depends(get_market_service),
):
    # FastAPI has already parsed the body; this bounds what a client may send
    # at the app level even when the request is otherwise well-formed.
    declared = request.headers.get("content-length")
    if declared and declared.isdigit():
        if int(declared) > settings.market_pricing_max_batch_body_bytes:
            raise MarketError(
                "payload_too_large",
                "Batch request body is too large.",
                status_code=413,
            )
    return await service.get_batch_prices(payload.keys, currency=payload.currency)
