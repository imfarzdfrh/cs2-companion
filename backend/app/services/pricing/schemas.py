"""Pydantic contracts for the CS2 Companion Market Pricing Engine (/v1/market/*)."""

from typing import Literal

from pydantic import BaseModel, Field

PriceStatus = Literal["fresh", "stale", "unavailable", "provider_disabled"]
ProviderState = Literal["disabled", "unauthorized", "multi-worker", "active"]


class MarketCapabilities(BaseModel):
    provider: str
    state: ProviderState
    enabled: bool
    defaultCurrency: str = "EUR"
    supportedCurrencies: list[str] = Field(default_factory=lambda: ["EUR", "USD", "GBP"])
    refreshIntervalSeconds: int
    lastSyncAt: str | None = None
    itemCount: int = 0
    note: str | None = None


class MarketPricePoint(BaseModel):
    skinKey: str
    marketHashName: str
    variant: str | None = None
    variantAmbiguous: bool = Field(
        False,
        description=(
            "True when multiple variants exist (e.g. Doppler phases) and the "
            "caller did not specify one; no generic price is substituted."
        ),
    )
    provider: str
    currency: str
    status: PriceStatus
    listingMinMinor: int | None = None
    listingMaxMinor: int | None = None
    listingMeanMinor: int | None = None
    listingMedianMinor: int | None = None
    suggestedPriceMinor: int | None = None
    quantity: int | None = None
    isStatTrak: bool = False
    isSouvenir: bool = False
    exterior: str | None = None
    weapon: str | None = None
    itemPage: str | None = None
    marketPage: str | None = None
    sourceUpdatedAt: str | None = None
    fetchedAt: str | None = None


class MarketCatalogResponse(BaseModel):
    provider: str
    currency: str
    status: PriceStatus
    page: int
    pageSize: int
    total: int
    lastSyncAt: str | None = None
    items: list[MarketPricePoint]


class BatchPriceRequest(BaseModel):
    keys: list[str] = Field(..., min_length=1, max_length=100)
    currency: str = Field("EUR", min_length=3, max_length=3)


class BatchPriceResponse(BaseModel):
    provider: str
    currency: str
    status: PriceStatus
    lastSyncAt: str | None = None
    items: dict[str, MarketPricePoint]


class SalesPeriodStats(BaseModel):
    minMinor: int | None = None
    maxMinor: int | None = None
    avgMinor: int | None = None
    medianMinor: int | None = None
    volume: int | None = None


class SalesHistoryResponse(BaseModel):
    skinKey: str
    marketHashName: str
    variant: str | None = None
    provider: str
    currency: str
    status: PriceStatus
    isAggregatedOnly: Literal[True] = Field(
        True,
        description=(
            "Skinport sales/history returns rolling period aggregates, not a "
            "time-series chart of individual completed sales."
        ),
    )
    last24Hours: SalesPeriodStats | None = None
    last7Days: SalesPeriodStats | None = None
    last30Days: SalesPeriodStats | None = None
    last90Days: SalesPeriodStats | None = None
    fetchedAt: str | None = None


class MarketErrorResponse(BaseModel):
    detail: str
    code: str
    retryAfter: int | None = None
