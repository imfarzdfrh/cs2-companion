"""Private, read-only Steam listing preview using documented CS2Cap endpoints.

At most three 100-row price pages plus one metadata request per refresh.
A shared, persistent four-hour pacing slot is claimed by PricingService
before the first request (<= 744 requests in a 31-day month on one DB/key).
No retries, no background fetches, no purchase or sale endpoints.
"""
import asyncio
import json
import math
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import httpx

from app.core.http_retry import parse_retry_after
from app.services.pricing.errors import MarketError
from app.services.pricing.identity import InvalidSkinIdentity, is_doppler_family, parse_skin_identity
from app.services.pricing.providers.base import build_catalog_snapshot
from app.services.pricing.schemas import MarketPricePoint

CS2CAP_BASE_URL = "https://api.cs2c.app/v1"
PREVIEW_PAGE_SIZE = 100
PREVIEW_PAGES = 3
PREVIEW_REFRESH_SECONDS = 14400
PREVIEW_MAX_ITEMS = PREVIEW_PAGE_SIZE * PREVIEW_PAGES
# Identity-encoded JSON only: cap accumulated bytes before parsing.
MAX_PRICE_BYTES = 2 * 1024 * 1024
MAX_METADATA_BYTES = 64 * 1024 * 1024
MAX_METADATA_ITEMS = 70000


def safe_artwork_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        url = urlsplit(value)
        if (
            url.scheme == "https"
            and url.netloc == "cdn.cs2c.app"
            and url.path.startswith("/images/")
            and not url.query
            and not url.fragment
            and not any(ord(ch) < 33 or ch == "\\" for ch in value)
        ):
            return value
    except ValueError:
        pass
    return None


def _integer(value: object, maximum: int) -> int | None:
    return value if type(value) is int and 0 <= value <= maximum else None


def _timestamp(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return date.astimezone(timezone.utc).isoformat() if date.tzinfo else None
    except ValueError:
        return None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and 0 < len(value) <= 120 else None


def _bad_payload():
    return MarketError("provider_invalid_response", "CS2Cap returned an invalid response.", status_code=502)


class CS2CapProvider:
    name = "cs2cap"

    def __init__(
        self, *, api_key: str, artwork_authorized: bool, timeout_seconds: float,
        before_send: Callable[[], Awaitable[None]] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = api_key
        self.artwork_authorized = artwork_authorized
        self.timeout_seconds = timeout_seconds
        self.before_send = before_send
        self.transport = transport

    async def _get(self, client, path, params, cap):
        if self.before_send is not None:
            await self.before_send()
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with client.stream("GET", CS2CAP_BASE_URL + path, params=params) as response:
                    if response.status_code == 429:
                        retry = parse_retry_after(response.headers.get("Retry-After"))
                        seconds = math.ceil(retry) if retry is not None and math.isfinite(retry) and retry > 0 else 0
                        raise MarketError("provider_rate_limited", "CS2Cap quota unavailable.", status_code=503, retry_after=max(330, seconds))
                    if response.status_code != 200:
                        raise MarketError("provider_unavailable", "CS2Cap could not supply data.", status_code=503)
                    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise _bad_payload()
                    body = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(body) + len(chunk) > cap:
                            raise MarketError("provider_payload_too_large", "CS2Cap response exceeded the preview size limit.", status_code=502)
                        body.extend(chunk)
                try:
                    data = await asyncio.to_thread(json.loads, body)
                except (ValueError, RecursionError) as exc:
                    raise _bad_payload() from exc
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise MarketError("provider_timeout", "CS2Cap did not answer in time.", status_code=503) from exc
        except httpx.HTTPError as exc:
            raise MarketError("provider_unavailable", "CS2Cap is unavailable.", status_code=503) from exc
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise _bad_payload()
        return data

    async def fetch_catalog(self, currency="EUR"):
        rows = []
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self.api_key}", "Accept-Encoding": "identity", "Accept": "application/json"},
            timeout=self.timeout_seconds, follow_redirects=False, transport=self.transport,
        ) as client:
            for page in range(PREVIEW_PAGES):
                data = await self._get(client, "/prices", {
                    "providers": "steam", "currency": currency, "limit": PREVIEW_PAGE_SIZE,
                    "offset": page * PREVIEW_PAGE_SIZE, "exclude_stale": "true",
                }, MAX_PRICE_BYTES)
                meta = data.get("meta")
                unavailable = meta.get("unavailable_providers", []) if isinstance(meta, dict) else None
                if not isinstance(meta, dict) or meta.get("currency") != currency or not isinstance(unavailable, list) or "steam" in unavailable:
                    raise _bad_payload()
                if len(data["items"]) > PREVIEW_PAGE_SIZE:
                    raise _bad_payload()
                rows.extend(data["items"])
                # exclude_stale may yield short pages. Continue until three
                # slots have been read, unless the provider reports the end.
                pagination = data.get("pagination")
                total = pagination.get("total") if isinstance(pagination, dict) else None
                if type(total) is int and total <= (page + 1) * PREVIEW_PAGE_SIZE:
                    break
            # Bulk catalog is documented with no limit; retain only exact IDs
            # present in the preview. Fetch metadata only when imagery is allowed.
            metadata = {}
            if self.artwork_authorized and rows:
                ids = {row.get("item_id") for row in rows if isinstance(row, dict) and type(row.get("item_id")) is int}
                data = await self._get(client, "/items", {}, MAX_METADATA_BYTES)
                if len(data["items"]) > MAX_METADATA_ITEMS:
                    raise _bad_payload()
                for item in data["items"]:
                    if isinstance(item, dict) and type(item.get("item_id")) is int and item["item_id"] in ids:
                        metadata[item["item_id"]] = item
                del data
        now = datetime.now(timezone.utc)
        points = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("provider") != "steam" or row.get("stale") is not False:
                continue
            # Steam does not differentiate phases. Never assign a generic quote
            # to a specific Doppler phase, nor render it as a phase price.
            if row.get("phase") is not None:
                continue
            name = row.get("market_hash_name")
            try:
                identity = parse_skin_identity(name)
            except InvalidSkinIdentity:
                continue
            item_id = _integer(row.get("item_id"), 2**53 - 1)
            price = _integer(row.get("lowest_ask"), 2**53 - 1)
            updated = _timestamp(row.get("last_updated"))
            if item_id is None or price is None or price == 0 or updated is None:
                continue
            item = metadata.get(item_id, {})
            if item.get("market_hash_name") != name or item.get("phase") is not None:
                item = {}
            ambiguous = is_doppler_family(name)
            rarity = item.get("rarity_color")
            points[identity.skin_key] = MarketPricePoint(
                skinKey=identity.skin_key, marketHashName=name, variantAmbiguous=ambiguous,
                provider=self.name, currency=currency, status="fresh",
                listingMinMinor=None if ambiguous else price,
                quantity=None if ambiguous else _integer(row.get("quantity"), 10**9),
                isStatTrak=identity.is_stattrak, isSouvenir=identity.is_souvenir,
                exterior=identity.exterior, weapon=_text(item.get("base_name")) if item.get("item_type") == "Weapon" else identity.weapon,
                marketPage="https://steamcommunity.com/market/listings/730/" + quote(name, safe=""),
                sourceUpdatedAt=updated, fetchedAt=now.isoformat(),
                imageUrl=None if ambiguous else safe_artwork_url(item.get("image_url")),
                rarityColor="#" + rarity if isinstance(rarity, str) and re.fullmatch(r"[A-Fa-f0-9]{6}", rarity) else None,
            )
        return build_catalog_snapshot(
            provider=self.name, currency=currency, fetched_at=now.isoformat(),
            fetched_at_epoch=now.timestamp(), items=points, max_items=PREVIEW_MAX_ITEMS,
        )

    async def fetch_sales_history(self, currency="EUR"):
        raise MarketError("provider_unavailable", "Steam sales aggregates are not available in this preview.", status_code=503)
