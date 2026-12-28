"""Abstract interface for authorized market data providers."""

from dataclasses import dataclass
from typing import Protocol

from app.services.pricing.schemas import MarketPricePoint, SalesHistoryResponse


@dataclass(frozen=True)
class CatalogSnapshot:
    provider: str
    currency: str
    fetched_at: str
    items: dict[str, MarketPricePoint]


@dataclass(frozen=True)
class SalesSnapshot:
    provider: str
    currency: str
    fetched_at: str
    items: dict[str, SalesHistoryResponse]


class MarketProvider(Protocol):
    name: str

    async def fetch_catalog(self, currency: str = "EUR") -> CatalogSnapshot: ...

    async def fetch_sales_history(self, currency: str = "EUR") -> SalesSnapshot: ...
