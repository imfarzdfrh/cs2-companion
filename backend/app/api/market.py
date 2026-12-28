"""Market data & pricing endpoints under /v1/market/.

All provider-backed routes fail closed (503 ``provider_disabled``) until both
``MARKET_PRICING_PROVIDER_ENABLED=true`` and
``MARKET_PRICING_PROVIDER_AUTHORIZED=true`` are configured.
"""

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.models.database import SessionLocal
from app.services.pricing.errors import MarketError
from app.services.pricing.limiter import DbMarketLimiter
from app.services.pricing.providers.disabled import DisabledMarketProvider
from app.services.pricing.providers.skinport import SkinportProvider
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


def _build_default_service() -> PricingService:
    state = settings.market_pricing_provider_state()
    if state == "active" and settings.market_pricing_provider == "skinport":
        provider = SkinportProvider(
            client_id=settings.skinport_client_id,
            client_secret=settings.skinport_client_secret,
            timeout_seconds=settings.market_pricing_timeout_seconds,
            max_compressed_bytes=settings.market_pricing_max_compressed_bytes,
            max_decompressed_bytes=settings.market_pricing_max_decompressed_bytes,
        )
    else:
        provider = DisabledMarketProvider()

    limiter = DbMarketLimiter(
        SessionLocal,
        max_per_window=settings.market_pricing_max_requests_per_window,
        window_seconds=settings.market_pricing_window_seconds,
        min_refresh_interval=float(settings.market_pricing_refresh_interval_seconds),
    )
    return PricingService(
        provider=provider,
        limiter=limiter,
        refresh_interval_seconds=settings.market_pricing_refresh_interval_seconds,
        default_currency=settings.market_pricing_default_currency,
    )


market_service = _build_default_service()


def _error_response(exc: MarketError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    body = MarketErrorResponse(
        detail=exc.detail,
        code=exc.code,
        retryAfter=exc.retry_after,
    )
    return JSONResponse(status_code=exc.status_code, content=body.model_dump(), headers=headers)


@router.get("/capabilities", response_model=MarketCapabilities)
def market_capabilities():
    return market_service.capabilities()


@router.get(
    "/catalog",
    response_model=MarketCatalogResponse,
    responses={502: {"model": MarketErrorResponse}, 503: {"model": MarketErrorResponse}},
)
async def market_catalog(
    currency: str = Query("EUR", min_length=3, max_length=3),
    page: int = Query(1, ge=1, le=500),
    page_size: int = Query(50, ge=1, le=100),
    search: str | None = Query(None, max_length=120),
):
    try:
        return await market_service.get_catalog(
            currency=currency,
            page=page,
            page_size=page_size,
            search=search,
        )
    except MarketError as exc:
        return _error_response(exc)


@router.get(
    "/items/{skin_key:path}/sales",
    response_model=SalesHistoryResponse,
    responses={502: {"model": MarketErrorResponse}, 503: {"model": MarketErrorResponse}},
)
async def market_item_sales(
    skin_key: str,
    currency: str = Query("EUR", min_length=3, max_length=3),
):
    try:
        return await market_service.get_sales_history(skin_key, currency=currency)
    except MarketError as exc:
        return _error_response(exc)


@router.get(
    "/items/{skin_key:path}",
    response_model=MarketPricePoint,
    responses={502: {"model": MarketErrorResponse}, 503: {"model": MarketErrorResponse}},
)
async def market_item_price(
    skin_key: str,
    currency: str = Query("EUR", min_length=3, max_length=3),
):
    try:
        return await market_service.get_item_price(skin_key, currency=currency)
    except MarketError as exc:
        return _error_response(exc)


@router.post(
    "/prices/batch",
    response_model=BatchPriceResponse,
    responses={502: {"model": MarketErrorResponse}, 503: {"model": MarketErrorResponse}},
)
async def market_batch_prices(payload: BatchPriceRequest):
    try:
        return await market_service.get_batch_prices(
            payload.keys,
            currency=payload.currency,
        )
    except MarketError as exc:
        return _error_response(exc)
