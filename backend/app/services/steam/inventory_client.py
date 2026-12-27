"""Reader for the public Steam Community inventory of one account.

``steamcommunity.com/inventory/{steamid}/730/2`` is the JSON interface behind
Steam's own inventory page. It is not part of the documented Steam Web API: it
takes no API key, has no published limits and can change without notice. It is
read anonymously, so it answers only for inventories their owner made public.
Behaviour verified against live responses is recorded in docs/INVENTORY.md.
"""

import asyncio
import json
import logging
import math
import random
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import settings
from app.services.faceit.client import _parse_retry_after

APP_ID = 730
CONTEXT_ID = "2"
INVENTORY_URL = "https://steamcommunity.com/inventory/{steam_id}/730/2"
# Identify the application honestly instead of imitating a browser or Steam.
USER_AGENT = "CS2Companion/0.1 (+https://github.com/imfarzdfrh/cs2-companion)"

MAX_ATTEMPTS = 3
MIN_PAGE_SIZE = 250
MAX_PAGES = 25
MAX_CONCURRENT = 2
REQUEST_TIMEOUT = 20.0
# Budget for one inventory, queueing included. It stays below the 60 seconds
# reverse proxies commonly allow, and the frontend waits slightly longer.
TOTAL_TIMEOUT = 45.0
PAGE_DELAY = 1.0
# The limit is per server IP and asking again extends the block, so a 429 pauses
# every inventory request of this process, longer each time it repeats.
RATE_LIMIT_COOLDOWN = 120.0
RATE_LIMIT_COOLDOWN_CAP = 1800.0
MAX_INLINE_WAIT = 5.0

logger = logging.getLogger("cs2.steam.inventory")

MESSAGES = {
    "inventory_private": (
        409,
        "Steam did not share this inventory. It is probably not set to Public.",
    ),
    "steam_rate_limited": (503, "Steam is limiting inventory requests. Try again later."),
    "steam_unavailable": (503, "Steam's inventory service is unavailable. Try again later."),
    "steam_timeout": (503, "Steam took too long to answer. Try again later."),
    "steam_invalid_response": (502, "Steam returned an unreadable inventory response."),
    "inventory_incomplete": (502, "Steam returned only part of the inventory."),
    "server_busy": (503, "Too many inventories are loading. Try again in a moment."),
    "refresh_cooldown": (429, "Your inventory was just refreshed. Try again in a moment."),
}


class InventoryError(Exception):
    """An expected failure with a stable code. Carries no upstream details."""

    def __init__(self, code, retry_after=None):
        self.status_code, self.message = MESSAGES[code]
        self.code = code
        self.retry_after = None if retry_after is None else max(1, math.ceil(retry_after))
        super().__init__(code)


@dataclass
class RawInventory:
    assets: dict = field(default_factory=dict)
    descriptions: dict = field(default_factory=dict)
    properties: dict = field(default_factory=dict)
    reported_count: int | None = None
    # Set when retrieval stopped before Steam's last page.
    partial_reason: str | None = None


def is_steam_id(value):
    return isinstance(value, str) and value.isascii() and value.isdigit() and len(value) == 17


def _requested_wait(response):
    """Usable Retry-After seconds, or None."""
    seconds = _parse_retry_after(response.headers.get("Retry-After") or "")
    return seconds if seconds is not None and math.isfinite(seconds) and seconds > 0 else None


def identifier(value):
    """Steam identifiers are decimal strings; anything else is rejected."""
    text = str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""
    return text if text.isascii() and text.isdigit() and len(text) <= 20 else None


def _parse_page(body):
    try:
        page = json.loads(body)
    except ValueError:
        raise InventoryError("steam_invalid_response") from None
    if not isinstance(page, dict) or page.get("success") not in (1, True):
        raise InventoryError("steam_invalid_response")
    # An empty inventory is {"total_inventory_count": 0, "success": 1}, with no
    # "assets" key. Without either there is no proof that it really is empty.
    if "assets" not in page and not isinstance(page.get("total_inventory_count"), int):
        raise InventoryError("steam_invalid_response")
    for key in ("assets", "descriptions", "asset_properties"):
        if not isinstance(page.get(key, []), list):
            raise InventoryError("steam_invalid_response")
    return page


class SteamInventoryClient:
    def __init__(self, transport=None, clock=time.monotonic, sleep=asyncio.sleep):
        self.transport = transport
        self._now = clock
        self._sleep = sleep
        self._cooldown_until = 0.0
        self._rate_limit_strikes = 0
        self._semaphore = None
        self._semaphore_loop = None

    def cooldown_remaining(self):
        return max(0.0, self._cooldown_until - self._now())

    def _raise_if_cooling(self):
        remaining = self.cooldown_remaining()
        if remaining > 0:
            raise InventoryError("steam_rate_limited", remaining)

    def _start_cooldown(self, requested):
        backoff = RATE_LIMIT_COOLDOWN * 2**self._rate_limit_strikes
        self._rate_limit_strikes = min(self._rate_limit_strikes + 1, 4)
        delay = min(max(backoff, requested or 0), RATE_LIMIT_COOLDOWN_CAP)
        self._cooldown_until = max(self._cooldown_until, self._now() + delay)

    def _slots(self):
        loop = asyncio.get_running_loop()
        if self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(MAX_CONCURRENT)
            self._semaphore_loop = loop
        return self._semaphore

    async def fetch(self, steam_id):
        """Read every page. Raises when nothing at all could be read."""
        if not is_steam_id(steam_id):
            raise InventoryError("steam_invalid_response")
        self._raise_if_cooling()
        started = self._now()
        slots = self._slots()
        try:
            await asyncio.wait_for(slots.acquire(), TOTAL_TIMEOUT / 2)
        except TimeoutError:
            raise InventoryError("server_busy", 10) from None
        try:
            async with httpx.AsyncClient(
                transport=self.transport,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            ) as http:
                result, pages = await self._read_pages(
                    http, steam_id, started + TOTAL_TIMEOUT
                )
        finally:
            slots.release()
        logger.info(
            "inventory retrieved pages=%d assets=%d reported=%s partial=%s seconds=%.1f",
            pages,
            len(result.assets),
            result.reported_count,
            result.partial_reason,
            self._now() - started,
        )
        return result

    async def _read_pages(self, http, steam_id, deadline):
        result = RawInventory()
        size = settings.steam_inventory_page_size
        cursor = None
        seen = set()
        pages = 0
        while True:
            try:
                page, size = await self._read_page(http, steam_id, cursor, size, deadline)
            except InventoryError as error:
                if not pages:
                    logger.warning("inventory unavailable code=%s", error.code)
                    raise
                result.partial_reason = error.code
                return result, pages
            pages += 1
            self._merge(result, page)
            # Steam filters hidden items after paging, so a short page is not
            # the last one. Only more_items says whether the list continues.
            if not page.get("more_items"):
                return result, pages
            cursor = identifier(page.get("last_assetid"))
            if cursor is None or cursor in seen:
                result.partial_reason = "repeated_cursor"
                return result, pages
            seen.add(cursor)
            if pages >= MAX_PAGES:
                result.partial_reason = "page_limit"
                return result, pages
            await self._sleep(PAGE_DELAY)

    @staticmethod
    def _merge(result, page):
        for asset in page.get("assets", []):
            asset_id = identifier(asset.get("assetid")) if isinstance(asset, dict) else None
            if asset_id is None:
                # Cannot be identified, so it cannot be listed: say so.
                result.partial_reason = "steam_invalid_response"
                continue
            result.assets.setdefault(asset_id, asset)
        for item in page.get("descriptions", []):
            if isinstance(item, dict):
                key = (identifier(item.get("classid")), identifier(item.get("instanceid")))
                result.descriptions.setdefault(key, item)
        for entry in page.get("asset_properties", []):
            if isinstance(entry, dict) and isinstance(entry.get("asset_properties"), list):
                result.properties.setdefault(
                    identifier(entry.get("assetid")), entry["asset_properties"]
                )
        total = page.get("total_inventory_count")
        if isinstance(total, int) and not isinstance(total, bool):
            result.reported_count = total

    async def _read_page(self, http, steam_id, cursor, size, deadline):
        """Return ``(page, size)``. ``size`` shrinks when Steam fails on large pages."""
        error = InventoryError("steam_timeout")
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                # Exponential backoff with full jitter on the second half.
                await self._sleep(2 ** (attempt - 1) * (0.5 + random.random() / 2))
                size = max(MIN_PAGE_SIZE, size // 2)
            # Another account's request may have been limited while this waited.
            self._raise_if_cooling()
            budget = min(REQUEST_TIMEOUT, deadline - self._now())
            if budget <= 0:
                raise InventoryError("steam_timeout")
            params = {"l": "english", "count": size}
            if cursor:
                params["start_assetid"] = cursor
            try:
                response = await asyncio.wait_for(
                    http.get(
                        INVENTORY_URL.format(steam_id=steam_id),
                        params=params,
                        timeout=budget,
                    ),
                    budget,
                )
            except (httpx.TimeoutException, TimeoutError):
                error = InventoryError("steam_timeout")
                continue
            except httpx.HTTPError:
                error = InventoryError("steam_unavailable")
                continue
            status = response.status_code
            requested_wait = _requested_wait(response)
            if status == 429:
                self._start_cooldown(requested_wait)
                raise InventoryError("steam_rate_limited", self.cooldown_remaining())
            if status in (401, 403):
                # A private inventory answers 403 with a JSON body ("null").
                # Anything else is Steam's edge refusing this server.
                private = response.content.strip()[:1] in (b"n", b"{", b"")
                raise InventoryError("inventory_private" if private else "steam_unavailable")
            if status >= 500 and requested_wait and requested_wait > MAX_INLINE_WAIT:
                raise InventoryError("steam_unavailable", requested_wait)
            if status >= 500 or status == 400:
                error = InventoryError("steam_unavailable")
                if requested_wait:
                    await self._sleep(requested_wait)
                continue
            if status != 200:
                raise InventoryError("steam_invalid_response")
            page = await asyncio.to_thread(_parse_page, response.content)
            self._rate_limit_strikes = 0
            return page, size
        raise error
