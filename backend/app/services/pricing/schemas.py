"""Pydantic contracts for the CS2 Companion Market Pricing Engine (/v1/market/*).

Phase 03.1.1 hardening notes:

- ``PriceStatus`` no longer contains ``provider_disabled``: a disabled or
  unauthorized provider raises a typed error instead of returning price
  objects, so it can never look like "a quote that happens to be empty".
- ``variantAmbiguous`` is set when the requested key addresses a family whose
  prices are variant-specific (Doppler phases, gems). The engine never
  substitutes one variant's quote for another.
- ``storageMode`` states that this release keeps snapshots in process memory
  only; no provider data is persisted to the database.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.services.pricing.identity import (
    MAX_SKIN_KEY_LENGTH,
    is_valid_skin_key,
)

PriceStatus = Literal["fresh", "stale", "unavailable"]
ProviderState = Literal["disabled", "unauthorized", "misconfigured", "active"]
StorageMode = Literal["memory"]


class MarketCapabilities(BaseModel):
    provider: str
    state: ProviderState
    enabled: bool
    defaultCurrency: str = "EUR"
    supportedCurrencies: list[str] = Field(default_factory=lambda: ["EUR"])
    catalogRefreshSeconds: int = 330
    salesRefreshSeconds: int = 330
    maxStaleSeconds: int = 3600
    lastSyncAt: str | None = None
    itemCount: int = 0
    lastSalesSyncAt: str | None = None
    salesItemCount: int = 0
    storageMode: StorageMode = "memory"
    limiterMode: Literal["persistent", "memory"] = Field(
        "memory",
        description=(
            "Where the shared provider quota lives. ``persistent`` is required "
            "whenever the provider is active: an in-process limiter would let "
            "every worker and replica spend the documented quota again."
        ),
    )
    decoderAvailable: bool = True
    note: str | None = None


class MarketPricePoint(BaseModel):
    skinKey: str
    marketHashName: str
    variant: str | None = None
    variantAmbiguous: bool = Field(
        False,
        description=(
            "True when the key addresses a variant family (e.g. Doppler phases) "
            "and no single variant quote applies; no generic price is substituted."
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
    imageUrl: str | None = None
    rarityColor: str | None = None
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

    @field_validator("keys")
    @classmethod
    def _validate_keys(cls, keys: list[str]) -> list[str]:
        seen: list[str] = []
        for key in keys:
            if not is_valid_skin_key(key):
                raise ValueError("invalid skin key")
            if len(key) > MAX_SKIN_KEY_LENGTH:
                raise ValueError("skin key too long")
            if key not in seen:
                seen.append(key)
        return seen

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, currency: str) -> str:
        return currency.strip().upper()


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
    variantAmbiguous: bool = Field(
        False,
        description=(
            "True when the provider reported variant-specific sales for this "
            "family but not for the requested key; no aggregate is substituted."
        ),
    )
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
