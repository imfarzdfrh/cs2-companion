"""Provider-independent snapshot types and their immutable indexes.

Snapshots are built once per refresh and are never mutated afterwards, so a
concurrent reader can page through a consistent catalog while a newer snapshot
is being assembled. Two derived indexes remove per-request work from the API:

- ``ordered`` + ``ordered_lower`` — the catalog sorted by ``skinKey`` with a
  pre-lowercased copy for case-insensitive search (previously the whole
  catalog was re-sorted and re-lowercased for every request).
- ``variant_prefixes`` — the ``"<name>::"`` prefixes of every variant key, so
  detecting "this family has phases" is a set lookup instead of a scan.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Protocol

from app.services.pricing.errors import MarketError
from app.services.pricing.identity import KEY_SEPARATOR
from app.services.pricing.schemas import MarketPricePoint, SalesHistoryResponse


def variant_prefix(key: str) -> str | None:
    if KEY_SEPARATOR not in key:
        return None
    return key.split(KEY_SEPARATOR, 1)[0] + KEY_SEPARATOR


def _prefixes(keys) -> frozenset[str]:
    found = set()
    for key in keys:
        prefix = variant_prefix(key)
        if prefix is not None:
            found.add(prefix)
    return frozenset(found)


@dataclass(frozen=True)
class CatalogSnapshot:
    provider: str
    currency: str
    fetched_at: str
    fetched_at_epoch: float
    items: Mapping[str, MarketPricePoint]
    ordered: tuple[MarketPricePoint, ...]
    ordered_lower: tuple[str, ...]
    variant_prefixes: frozenset[str]

    def __len__(self) -> int:
        return len(self.ordered)

    def has_variants(self, market_hash_name: str) -> bool:
        return f"{market_hash_name}{KEY_SEPARATOR}" in self.variant_prefixes


@dataclass(frozen=True)
class SalesSnapshot:
    provider: str
    currency: str
    fetched_at: str
    fetched_at_epoch: float
    items: Mapping[str, SalesHistoryResponse]
    variant_prefixes: frozenset[str]

    def __len__(self) -> int:
        return len(self.items)

    def has_variants(self, market_hash_name: str) -> bool:
        return f"{market_hash_name}{KEY_SEPARATOR}" in self.variant_prefixes


def build_catalog_snapshot(
    *,
    provider: str,
    currency: str,
    fetched_at: str,
    fetched_at_epoch: float,
    items: Mapping[str, MarketPricePoint],
    max_items: int,
) -> CatalogSnapshot:
    """Freeze a catalog snapshot and build its indexes.

    An empty catalog is rejected: for ``app_id=730`` an empty payload proves
    the response was truncated or wrong, and letting it replace a good
    snapshot would erase every price the UI is showing.
    """
    if not items:
        raise MarketError(
            "provider_empty_response",
            "Provider returned no market items; keeping the last known snapshot.",
            status_code=502,
        )
    if len(items) > max_items:
        raise MarketError(
            "provider_payload_too_large",
            "Provider returned more market items than this deployment accepts.",
            status_code=502,
        )
    frozen = MappingProxyType(dict(items))
    ordered = tuple(sorted(frozen.values(), key=lambda point: point.skinKey))
    return CatalogSnapshot(
        provider=provider,
        currency=currency,
        fetched_at=fetched_at,
        fetched_at_epoch=fetched_at_epoch,
        items=frozen,
        ordered=ordered,
        ordered_lower=tuple(point.skinKey.lower() for point in ordered),
        variant_prefixes=_prefixes(frozen.keys()),
    )


def build_sales_snapshot(
    *,
    provider: str,
    currency: str,
    fetched_at: str,
    fetched_at_epoch: float,
    items: Mapping[str, SalesHistoryResponse],
    max_items: int,
) -> SalesSnapshot:
    if not items:
        raise MarketError(
            "provider_empty_response",
            "Provider returned no sales history; keeping the last known snapshot.",
            status_code=502,
        )
    if len(items) > max_items:
        raise MarketError(
            "provider_payload_too_large",
            "Provider returned more sales aggregates than this deployment accepts.",
            status_code=502,
        )
    frozen = MappingProxyType(dict(items))
    return SalesSnapshot(
        provider=provider,
        currency=currency,
        fetched_at=fetched_at,
        fetched_at_epoch=fetched_at_epoch,
        items=frozen,
        variant_prefixes=_prefixes(frozen.keys()),
    )


class MarketProvider(Protocol):
    name: str

    async def fetch_catalog(self, currency: str = "EUR") -> CatalogSnapshot: ...

    async def fetch_sales_history(self, currency: str = "EUR") -> SalesSnapshot: ...
