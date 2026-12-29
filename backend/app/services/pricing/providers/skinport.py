"""Official Skinport REST API adapter (https://docs.skinport.com/).

Only documented endpoints are used: ``GET /v1/items`` and
``GET /v1/sales/history`` for ``app_id=730``. No live request is made unless
the deployment owner enables *and* authorizes the provider; the default
provider gate is fail-closed (see ``Settings.market_pricing_provider_state``
and docs/PROVIDERS.md).

Operational rules enforced here (Phase 03.1.1):

- ``Accept-Encoding: br`` is mandatory (Skinport answers ``406`` otherwise)
  and the body is decompressed by this adapter with a hard output ceiling and
  an explicit completeness check, because the previous implementation called
  ``brotli.Decompressor.finish()`` — an API that does not exist in
  ``brotli 1.1.0`` — so *every* valid Brotli response was rejected.
- Any other ``Content-Encoding`` is refused instead of being handed to the
  JSON parser as opaque bytes.
- Compressed and decompressed sizes are bounded while streaming; decompression
  happens in a worker thread so a large payload cannot block the event loop.
- Money is parsed with ``json.loads(..., parse_float=Decimal)`` and converted
  to integer minor units; missing/invalid values stay ``None`` and values that
  would overflow a ``BIGINT`` are dropped rather than raising.
- Provider-supplied ``item_page`` / ``market_page`` URLs are only forwarded
  when they are HTTPS on a known marketplace host.
- HTTP 429 propagates a cooldown of at least 330 s (raised by ``Retry-After``),
  never a shorter one, and is never retried inline.
"""

import asyncio
import base64
import json
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urlsplit

import httpx

from app.core.http_retry import parse_retry_after
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import InvalidSkinIdentity, parse_skin_identity
from app.services.pricing.money import normalize_currency, to_minor_units
from app.services.pricing.providers.base import (
    CatalogSnapshot,
    SalesSnapshot,
    build_catalog_snapshot,
    build_sales_snapshot,
)
from app.services.pricing.schemas import (
    MarketPricePoint,
    SalesHistoryResponse,
    SalesPeriodStats,
)

SKINPORT_BASE_URL = "https://api.skinport.com/v1"
# > 5-minute fixed window; a retry inside the block only extends it.
SKINPORT_MIN_429_COOLDOWN_SECONDS = 330
SKINPORT_MAX_429_COOLDOWN_SECONDS = 3600

USER_AGENT = "CS2Companion/0.1 (+https://github.com/imfarzdfrh/cs2-companion)"

# Hosts a provider-supplied navigation URL may point at. Anything else is
# dropped instead of being surfaced to a client.
# The documented payload emits ``item_page`` = https://skinport.com/item/... and
# ``market_page`` = https://skinport.com/market/... — nothing else is forwarded.
ALLOWED_EXTERNAL_HOSTS = frozenset({"skinport.com", "www.skinport.com"})
MAX_EXTERNAL_URL_LENGTH = 512
MAX_QUANTITY = 10**9
MAX_VOLUME = 10**9


def _iso_from_unix(value: object) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
        except (OSError, OverflowError, ValueError):
            return None
    return None


def _safe_external_url(raw: object) -> str | None:
    """Only well-formed HTTPS URLs on known marketplace hosts are forwarded."""
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()
    if not candidate or len(candidate) > MAX_EXTERNAL_URL_LENGTH:
        return None
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if parts.scheme != "https":
        return None
    if parts.username or parts.password:
        return None
    host = (parts.hostname or "").lower()
    if host not in ALLOWED_EXTERNAL_HOSTS:
        return None
    return candidate


def _count(value: object, *, maximum: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > maximum:
        return None
    return value


def _parse_period(raw: object, currency: str) -> SalesPeriodStats | None:
    if not isinstance(raw, dict):
        return None
    return SalesPeriodStats(
        minMinor=to_minor_units(raw.get("min"), currency),
        maxMinor=to_minor_units(raw.get("max"), currency),
        avgMinor=to_minor_units(raw.get("avg"), currency),
        medianMinor=to_minor_units(raw.get("median"), currency),
        volume=_count(raw.get("volume"), maximum=MAX_VOLUME),
    )


def _entry_currency(entry: dict) -> str | None:
    raw = entry.get("currency")
    return raw.strip().upper() if isinstance(raw, str) and raw.strip() else None


def _reject_currency_mismatch(entry: dict, currency: str) -> None:
    """A payload in another currency must never be labelled with ours."""
    reported = _entry_currency(entry)
    if reported is not None and reported != currency:
        raise MarketError(
            "provider_currency_mismatch",
            "Provider returned prices in a different currency than requested.",
            status_code=502,
        )


def _identity_for(entry: dict):
    """Parse the composite identity, or ``None`` when it is unusable.

    A ``version`` that is present but malformed makes the entry invalid: it
    must not degrade to the generic key, which is how two distinct variants
    previously collapsed into one quote.
    """
    name = entry.get("market_hash_name")
    if not isinstance(name, str):
        return None
    version = entry.get("version")
    if version is not None and not isinstance(version, str):
        return None
    try:
        return parse_skin_identity(name, version)
    except InvalidSkinIdentity:
        return None


def _same_point(first: MarketPricePoint, second: MarketPricePoint) -> bool:
    return (
        first.listingMinMinor == second.listingMinMinor
        and first.listingMaxMinor == second.listingMaxMinor
        and first.listingMeanMinor == second.listingMeanMinor
        and first.listingMedianMinor == second.listingMedianMinor
        and first.suggestedPriceMinor == second.suggestedPriceMinor
        and first.quantity == second.quantity
    )


def parse_skinport_items_payload(
    payload: object,
    currency: str,
    fetched_at: str,
    *,
    max_items: int = 200000,
) -> dict[str, MarketPricePoint]:
    """Parse ``/v1/items`` into ``skin_key -> MarketPricePoint``."""
    if not isinstance(payload, list):
        raise MarketError(
            "provider_invalid_response",
            "Skinport /v1/items response must be a JSON array.",
            status_code=502,
        )
    if not payload:
        raise MarketError(
            "provider_empty_response",
            "Skinport returned an empty item list.",
            status_code=502,
        )
    ccy = normalize_currency(currency)
    items: dict[str, MarketPricePoint] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        _reject_currency_mismatch(entry, ccy)
        ident = _identity_for(entry)
        if ident is None:
            continue
        point = MarketPricePoint(
            skinKey=ident.skin_key,
            marketHashName=ident.market_hash_name,
            variant=ident.variant,
            provider="skinport",
            currency=ccy,
            status="fresh",
            listingMinMinor=to_minor_units(entry.get("min_price"), ccy),
            listingMaxMinor=to_minor_units(entry.get("max_price"), ccy),
            listingMeanMinor=to_minor_units(entry.get("mean_price"), ccy),
            listingMedianMinor=to_minor_units(entry.get("median_price"), ccy),
            suggestedPriceMinor=to_minor_units(entry.get("suggested_price"), ccy),
            quantity=_count(entry.get("quantity"), maximum=MAX_QUANTITY),
            isStatTrak=ident.is_stattrak,
            isSouvenir=ident.is_souvenir,
            exterior=ident.exterior,
            weapon=ident.weapon,
            itemPage=_safe_external_url(entry.get("item_page")),
            marketPage=_safe_external_url(entry.get("market_page")),
            sourceUpdatedAt=_iso_from_unix(entry.get("updated_at")),
            fetchedAt=fetched_at,
        )
        existing = items.get(ident.skin_key)
        if existing is not None:
            # Duplicate identical rows are harmless; conflicting rows for one
            # identity are ambiguous data and must not be resolved by "last
            # writer wins".
            if not _same_point(existing, point):
                raise MarketError(
                    "provider_invalid_response",
                    "Skinport returned conflicting prices for one market item.",
                    status_code=502,
                )
            continue
        items[ident.skin_key] = point
        if len(items) > max_items:
            raise MarketError(
                "provider_payload_too_large",
                "Skinport returned more items than this deployment accepts.",
                status_code=502,
            )
    if not items:
        raise MarketError(
            "provider_empty_response",
            "Skinport response contained no usable market items.",
            status_code=502,
        )
    return items


def parse_skinport_sales_payload(
    payload: object,
    currency: str,
    fetched_at: str,
    *,
    max_items: int = 200000,
) -> dict[str, SalesHistoryResponse]:
    """Parse ``/v1/sales/history`` into ``skin_key -> SalesHistoryResponse``."""
    if not isinstance(payload, list):
        raise MarketError(
            "provider_invalid_response",
            "Skinport /v1/sales/history response must be a JSON array.",
            status_code=502,
        )
    if not payload:
        raise MarketError(
            "provider_empty_response",
            "Skinport returned an empty sales history.",
            status_code=502,
        )
    ccy = normalize_currency(currency)
    items: dict[str, SalesHistoryResponse] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        _reject_currency_mismatch(entry, ccy)
        ident = _identity_for(entry)
        if ident is None:
            continue
        record = SalesHistoryResponse(
            skinKey=ident.skin_key,
            marketHashName=ident.market_hash_name,
            variant=ident.variant,
            provider="skinport",
            currency=ccy,
            status="fresh",
            isAggregatedOnly=True,
            last24Hours=_parse_period(entry.get("last_24_hours"), ccy),
            last7Days=_parse_period(entry.get("last_7_days"), ccy),
            last30Days=_parse_period(entry.get("last_30_days"), ccy),
            last90Days=_parse_period(entry.get("last_90_days"), ccy),
            fetchedAt=fetched_at,
        )
        if ident.skin_key in items:
            continue
        items[ident.skin_key] = record
        if len(items) > max_items:
            raise MarketError(
                "provider_payload_too_large",
                "Skinport returned more sales aggregates than this deployment accepts.",
                status_code=502,
            )
    if not items:
        raise MarketError(
            "provider_empty_response",
            "Skinport response contained no usable sales aggregates.",
            status_code=502,
        )
    return items


def decode_brotli_bounded(raw: bytes, max_decompressed_bytes: int) -> bytes:
    """Decompress Brotli with a strict output ceiling and completeness check.

    ``brotli 1.1.0`` exposes ``Decompressor.process()`` and
    ``is_finished()`` only — there is no ``finish()``. A stream that ends
    before ``is_finished()`` reports True is truncated and rejected, so half a
    payload can never be parsed as if it were complete.
    """
    try:
        import brotli
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise MarketError(
            "provider_decoder_unavailable",
            "Brotli decoder is not installed on the backend.",
            status_code=500,
        ) from exc

    decompressor = brotli.Decompressor()
    out = bytearray()
    chunk_size = 65536
    try:
        for offset in range(0, len(raw), chunk_size):
            piece = decompressor.process(raw[offset : offset + chunk_size])
            if len(out) + len(piece) > max_decompressed_bytes:
                raise MarketError(
                    "provider_payload_too_large",
                    "Decompressed provider response exceeded the configured limit.",
                    status_code=502,
                )
            out.extend(piece)
            if decompressor.is_finished() and offset + chunk_size < len(raw):
                raise MarketError(
                    "provider_invalid_response",
                    "Provider response contained trailing data after the Brotli stream.",
                    status_code=502,
                )
        if not decompressor.is_finished():
            raise MarketError(
                "provider_invalid_response",
                "Provider response ended before the Brotli stream was complete.",
                status_code=502,
            )
    except MarketError:
        raise
    except Exception as exc:
        raise MarketError(
            "provider_invalid_response",
            "Failed to decode the Brotli response from Skinport.",
            status_code=502,
        ) from exc
    if len(out) > max_decompressed_bytes:
        raise MarketError(
            "provider_payload_too_large",
            "Decompressed provider response exceeded the configured limit.",
            status_code=502,
        )
    return bytes(out)


def decode_response_body(
    raw: bytes,
    content_encoding: str | None,
    *,
    max_decompressed_bytes: int,
) -> object:
    """Validate the encoding, decode and parse JSON with decimal money.

    Runs in a worker thread: Brotli decoding and JSON parsing of a multi-
    megabyte catalog are CPU-bound and must not block the event loop.
    """
    encoding = (content_encoding or "").strip().lower()
    tokens = [token.strip() for token in encoding.split(",") if token.strip()]
    if not tokens or tokens == ["identity"]:
        body = raw
    elif tokens == ["br"]:
        body = decode_brotli_bounded(raw, max_decompressed_bytes)
    else:
        raise MarketError(
            "provider_encoding_unsupported",
            "Provider used an unsupported content encoding.",
            status_code=502,
        )
    if len(body) > max_decompressed_bytes:
        raise MarketError(
            "provider_payload_too_large",
            "Provider response exceeded the configured limit.",
            status_code=502,
        )
    try:
        return json.loads(body.decode("utf-8"), parse_float=Decimal)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise MarketError(
            "provider_invalid_response",
            "Skinport returned malformed JSON.",
            status_code=502,
        ) from exc


class SkinportProvider:
    name = "skinport"

    def __init__(
        self,
        *,
        base_url: str = SKINPORT_BASE_URL,
        client_id: str = "",
        client_secret: str = "",
        timeout_seconds: float = 20.0,
        max_compressed_bytes: int = 16 * 1024 * 1024,
        max_decompressed_bytes: int = 64 * 1024 * 1024,
        max_items: int = 60000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._timeout = timeout_seconds
        self._max_compressed = max_compressed_bytes
        self._max_decompressed = max_decompressed_bytes
        self._max_items = max_items
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept-Encoding": "br",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self._client_id and self._client_secret:
            token = base64.b64encode(
                f"{self._client_id}:{self._client_secret}".encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    def _rate_limited(self, retry_after_header: str | None) -> MarketError:
        requested = parse_retry_after(retry_after_header)
        requested = 0.0 if requested is None else max(0.0, requested)
        cooldown = max(float(SKINPORT_MIN_429_COOLDOWN_SECONDS), min(requested, SKINPORT_MAX_429_COOLDOWN_SECONDS))
        return MarketError(
            "provider_rate_limited",
            "Skinport rate limit reached; cooling down.",
            status_code=503,
            retry_after=max(1, int(round(cooldown))),
        )

    async def _get_json(self, path: str, params: dict[str, str | int]) -> object:
        url = f"{self._base_url}{path}"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                async with client.stream(
                    "GET", url, params=params, headers=self._headers()
                ) as resp:
                    if resp.status_code == 429:
                        raise self._rate_limited(resp.headers.get("Retry-After"))
                    if resp.status_code >= 400:
                        raise MarketError(
                            "provider_unavailable",
                            f"Skinport returned HTTP {resp.status_code}.",
                            status_code=503,
                        )
                    raw = bytearray()
                    async for chunk in resp.aiter_raw():
                        if len(raw) + len(chunk) > self._max_compressed:
                            raise MarketError(
                                "provider_payload_too_large",
                                "Compressed provider response exceeded the configured limit.",
                                status_code=502,
                            )
                        raw.extend(chunk)
                    encoding = resp.headers.get("Content-Encoding")
        except MarketError:
            raise
        except httpx.TimeoutException as exc:
            raise MarketError(
                "provider_timeout",
                "Skinport request timed out.",
                status_code=503,
            ) from exc
        except httpx.HTTPError as exc:
            raise MarketError(
                "provider_unavailable",
                "Skinport network error.",
                status_code=503,
            ) from exc

        return await asyncio.to_thread(
            decode_response_body,
            bytes(raw),
            encoding,
            max_decompressed_bytes=self._max_decompressed,
        )

    async def fetch_catalog(self, currency: str = "EUR") -> CatalogSnapshot:
        ccy = normalize_currency(currency)
        payload = await self._get_json(
            "/items",
            {"app_id": 730, "currency": ccy, "tradable": 0},
        )
        fetched_at = datetime.now(timezone.utc)
        items = parse_skinport_items_payload(
            payload, ccy, fetched_at.isoformat(), max_items=self._max_items
        )
        return build_catalog_snapshot(
            provider=self.name,
            currency=ccy,
            fetched_at=fetched_at.isoformat(),
            fetched_at_epoch=fetched_at.timestamp(),
            items=items,
            max_items=self._max_items,
        )

    async def fetch_sales_history(self, currency: str = "EUR") -> SalesSnapshot:
        ccy = normalize_currency(currency)
        payload = await self._get_json(
            "/sales/history",
            {"app_id": 730, "currency": ccy},
        )
        fetched_at = datetime.now(timezone.utc)
        items = parse_skinport_sales_payload(
            payload, ccy, fetched_at.isoformat(), max_items=self._max_items
        )
        return build_sales_snapshot(
            provider=self.name,
            currency=ccy,
            fetched_at=fetched_at.isoformat(),
            fetched_at_epoch=fetched_at.timestamp(),
            items=items,
            max_items=self._max_items,
        )
