"""Official Skinport REST API adapter (https://docs.skinport.com/).

Only documented endpoints are used:
- GET /v1/items
- GET /v1/sales/history

Operational rules enforced by this adapter:
- Always sends ``Accept-Encoding: br`` (required; otherwise Skinport returns 406).
- Uses optional Basic auth when both ``client_id`` and ``client_secret`` are provided
  so requests count against the account quota rather than the shared IPv4 /24 block.
- Enforces strict compressed and decompressed response-size caps while streaming.
- Parses all money via ``Decimal`` into integer minor units; missing prices stay ``None``.
- Preserves composite ``market_hash_name::version_slug`` keys for Doppler phases/gems.
- Never retries immediately on HTTP 429; propagates a 5.5-minute cooldown deadline.
"""

import base64
import json
from datetime import datetime, timezone

import httpx

from app.core.http_retry import parse_retry_after
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import parse_skin_identity
from app.services.pricing.money import normalize_currency, to_minor_units
from app.services.pricing.providers.base import CatalogSnapshot, SalesSnapshot
from app.services.pricing.schemas import (
    MarketPricePoint,
    SalesHistoryResponse,
    SalesPeriodStats,
)

SKINPORT_BASE_URL = "https://api.skinport.com/v1"
SKINPORT_MIN_429_COOLDOWN_SECONDS = 330  # 5.5 min > 5 min fixed window


def _iso_from_unix(value: object) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
        except (OSError, OverflowError, ValueError):
            return None
    return None


def _parse_period(raw: object, currency: str) -> SalesPeriodStats | None:
    if not isinstance(raw, dict):
        return None
    volume_raw = raw.get("volume")
    volume = int(volume_raw) if isinstance(volume_raw, int) and not isinstance(volume_raw, bool) and volume_raw >= 0 else None
    return SalesPeriodStats(
        minMinor=to_minor_units(raw.get("min"), currency),
        maxMinor=to_minor_units(raw.get("max"), currency),
        avgMinor=to_minor_units(raw.get("avg"), currency),
        medianMinor=to_minor_units(raw.get("median"), currency),
        volume=volume,
    )


def parse_skinport_items_payload(
    payload: object,
    currency: str,
    fetched_at: str,
) -> dict[str, MarketPricePoint]:
    if not isinstance(payload, list):
        raise MarketError(
            "provider_invalid_response",
            "Skinport /v1/items response must be a JSON array.",
            status_code=502,
        )
    ccy = normalize_currency(currency)
    items: dict[str, MarketPricePoint] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        name = entry.get("market_hash_name")
        if not isinstance(name, str) or not name.strip():
            continue
        ident = parse_skin_identity(name, entry.get("version"))
        qty_raw = entry.get("quantity")
        quantity = int(qty_raw) if isinstance(qty_raw, int) and not isinstance(qty_raw, bool) and qty_raw >= 0 else None
        items[ident.skin_key] = MarketPricePoint(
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
            quantity=quantity,
            isStatTrak=ident.is_stattrak,
            isSouvenir=ident.is_souvenir,
            exterior=ident.exterior,
            weapon=ident.weapon,
            itemPage=entry.get("item_page") if isinstance(entry.get("item_page"), str) else None,
            marketPage=entry.get("market_page") if isinstance(entry.get("market_page"), str) else None,
            sourceUpdatedAt=_iso_from_unix(entry.get("updated_at")),
            fetchedAt=fetched_at,
        )
    return items


def parse_skinport_sales_payload(
    payload: object,
    currency: str,
    fetched_at: str,
) -> dict[str, SalesHistoryResponse]:
    if not isinstance(payload, list):
        raise MarketError(
            "provider_invalid_response",
            "Skinport /v1/sales/history response must be a JSON array.",
            status_code=502,
        )
    ccy = normalize_currency(currency)
    items: dict[str, SalesHistoryResponse] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        name = entry.get("market_hash_name")
        if not isinstance(name, str) or not name.strip():
            continue
        ident = parse_skin_identity(name, entry.get("version"))
        items[ident.skin_key] = SalesHistoryResponse(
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
    return items


def _decode_brotli_bounded(raw: bytes, max_decompressed_bytes: int) -> bytes:
    """Decompress Brotli bytes with a strict output ceiling to prevent zip bombs."""
    try:
        import brotli
    except ImportError as exc:
        raise MarketError(
            "brotli_unavailable",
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
                    "Decompressed provider response exceeded configured limit.",
                    status_code=502,
                )
            out.extend(piece)
        tail = decompressor.finish()
        if len(out) + len(tail) > max_decompressed_bytes:
            raise MarketError(
                "provider_payload_too_large",
                "Decompressed provider response exceeded configured limit.",
                status_code=502,
            )
        out.extend(tail)
    except MarketError:
        raise
    except Exception as exc:
        raise MarketError(
            "provider_invalid_response",
            "Failed to decode Brotli response from Skinport.",
            status_code=502,
        ) from exc
    return bytes(out)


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
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._timeout = timeout_seconds
        self._max_compressed = max_compressed_bytes
        self._max_decompressed = max_decompressed_bytes
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Accept-Encoding": "br", "Accept": "application/json"}
        if self._client_id and self._client_secret:
            token = base64.b64encode(
                f"{self._client_id}:{self._client_secret}".encode("utf-8")
            ).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    async def _get_json(self, path: str, params: dict[str, str | int]) -> object:
        url = f"{self._base_url}{path}"
        async with httpx.AsyncClient(
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            try:
                async with client.stream("GET", url, params=params, headers=self._headers()) as resp:
                    if resp.status_code == 429:
                        ra = parse_retry_after(resp.headers.get("Retry-After"))
                        wait = max(SKINPORT_MIN_429_COOLDOWN_SECONDS, int(ra) if ra else 0)
                        raise MarketError(
                            "provider_rate_limited",
                            "Skinport rate limit reached; cooling down.",
                            status_code=503,
                            retry_after=wait,
                        )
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
                                "Compressed provider response exceeded configured limit.",
                                status_code=502,
                            )
                        raw.extend(chunk)
                    encoding = resp.headers.get("Content-Encoding", "").lower()
                    body = (
                        _decode_brotli_bounded(bytes(raw), self._max_decompressed)
                        if "br" in encoding
                        else bytes(raw)
                    )
                    if len(body) > self._max_decompressed:
                        raise MarketError(
                            "provider_payload_too_large",
                            "Provider response exceeded configured limit.",
                            status_code=502,
                        )
                    try:
                        return json.loads(body.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise MarketError(
                            "provider_invalid_response",
                            "Skinport returned malformed JSON.",
                            status_code=502,
                        ) from exc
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

    async def fetch_catalog(self, currency: str = "EUR") -> CatalogSnapshot:
        ccy = normalize_currency(currency)
        payload = await self._get_json(
            "/items",
            {"app_id": 730, "currency": ccy, "tradable": 0},
        )
        fetched_at = datetime.now(timezone.utc).isoformat()
        return CatalogSnapshot(
            provider=self.name,
            currency=ccy,
            fetched_at=fetched_at,
            items=parse_skinport_items_payload(payload, ccy, fetched_at),
        )

    async def fetch_sales_history(self, currency: str = "EUR") -> SalesSnapshot:
        ccy = normalize_currency(currency)
        payload = await self._get_json(
            "/sales/history",
            {"app_id": 730, "currency": ccy},
        )
        fetched_at = datetime.now(timezone.utc).isoformat()
        return SalesSnapshot(
            provider=self.name,
            currency=ccy,
            fetched_at=fetched_at,
            items=parse_skinport_sales_payload(payload, ccy, fetched_at),
        )
