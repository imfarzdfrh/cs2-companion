"""Default fail-closed provider used when market pricing is disabled."""

from app.services.pricing.errors import MarketError
from app.services.pricing.providers.base import CatalogSnapshot, SalesSnapshot


class DisabledMarketProvider:
    name = "none"

    async def fetch_catalog(self, currency: str = "EUR") -> CatalogSnapshot:
        raise MarketError(
            "provider_disabled",
            "Market pricing provider is disabled.",
            status_code=503,
        )

    async def fetch_sales_history(self, currency: str = "EUR") -> SalesSnapshot:
        raise MarketError(
            "provider_disabled",
            "Market pricing provider is disabled.",
            status_code=503,
        )
