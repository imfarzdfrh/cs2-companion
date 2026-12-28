"""Reader for the public Steam Community inventory of one account.

``steamcommunity.com/inventory/{steamid}/730/2`` is the JSON interface behind
Steam's own inventory page. It is not part of the documented Steam Web API: it
takes no API key, has no published limits and can change without notice. It is
read anonymously, so it answers only for inventories their owner made public.
Behaviour verified against live responses is recorded in docs/INVENTORY.md.

The reader is fail closed: it refuses to run unless the deployment owner has
both enabled and explicitly authorized the provider (see
``Settings.inventory_provider_state`` and docs/PROVIDERS.md). Every hardening
bound here exists because the endpoint is undocumented: the per-account item
cap, the per-page byte cap, the per-day request budget and the provider-wide
pacing each bound a way an undocumented interface could hurt this server or
Steam.
"""

import asyncio
import json
import logging
import math
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from app.core.config import settings
from app.core.http_retry import parse_retry_after
from app.services.steam.provider_limiter import (
    RATE_LIMIT_COOLDOWN,
    RATE_LIMIT_COOLDOWN_CAP,
    DbProviderLimiter,
    InMemoryProviderLimiter,
    LimiterUnavailableError,
)

APP_ID = 730
CONTEXT_ID = "2"
INVENTORY_URL = "https://steamcommunity.com/inventory/{steam_id}/730/2"
# Identify the application honestly instead of imitating a browser or Steam.
USER_AGENT = "CS2Companion/0.1 (+https://github.com/imfarzdfrh/cs2-companion)"

MAX_ATTEMPTS = 3
MIN_PAGE_SIZE = 250
MAX_PAGES = 25
REQUEST_TIMEOUT = 20.0
# Budget for one inventory, queueing included. It stays below the 60 seconds
# reverse proxies commonly allow, and the frontend waits slightly longer.
TOTAL_TIMEOUT = 45.0
PAGE_DELAY = 1.0
# RATE_LIMIT_COOLDOWN/CAP live in provider_limiter (shared with the
# database-backed limiter); re-exported here for existing callers/tests.
MAX_INLINE_WAIT = 5.0

logger = logging.getLogger("cs2.steam.inventory")

MESSAGES = {
    "provider_disabled": (
        503,
        "The inventory provider is disabled. The server owner has to authorize it first.",
    ),
    "inventory_private": (
        409,
        "Steam did not share this inventory. It is probably not set to Public.",
    ),
    # A refusal Steam did not explain. Unlike inventory_private this is not a
    # confirmed privacy status; it must not be shown to users as "private".
    "inventory_refused_unknown": (
        503,
        "Steam refused the inventory request without saying why. Try again later.",
    ),
    "steam_rate_limited": (503, "Steam is limiting inventory requests. Try again later."),
    "steam_unavailable": (503, "Steam's inventory service is unavailable. Try again later."),
    "steam_timeout": (503, "Steam took too long to answer. Try again later."),
    "steam_invalid_response": (502, "Steam returned an unreadable inventory response."),
    "steam_payload_too_large": (
        502,
        "Steam returned an inventory page that is too large to accept.",
    ),
    "daily_budget_exhausted": (
        503,
        "The inventory service reached its daily request budget. Try again tomorrow.",
    ),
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


def _requested_wait(headers):
    """Usable Retry-After seconds from response headers, or None."""
    seconds = parse_retry_after(headers.get("Retry-After") or "")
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


def _confirmed_private(body):
    """True only for the exact body reported for a private inventory.

    Third-party reports (not live-checked by this project, see
    docs/INVENTORY.md) describe a non-public inventory answering 403 with
    the JSON literal ``null``. The mapping is kept deliberately narrow:
    any other 403 body — an error page, a JSON object from Steam's edge,
    an empty or truncated body — does not identify a private inventory
    and stays an unknown refusal rather than a claimed fact.
    """
    return body.strip() == b"null"


class SteamInventoryClient:
    def __init__(self, transport=None, clock=time.monotonic, sleep=asyncio.sleep, date_fn=None, limiter=None):
        self.transport = transport
        self._now = clock
        self._sleep = sleep
        self._date_fn = date_fn or (lambda: datetime.now(timezone.utc))
        # Provider-wide protections (budget, cooldown, pacing). The default
        # limiter is process-local; production passes DbProviderLimiter so
        # workers/replicas sharing the database share one budget.
        self._limiter = limiter or InMemoryProviderLimiter(clock, self._date_fn)
        self._semaphore = None
        self._semaphore_loop = None

    def cooldown_remaining(self):
        return self._limiter.cooldown_remaining(self._now(), self._date_fn())

    def requests_today(self):
        """Upstream page requests made on the current UTC day."""
        return self._limiter.requests_today(self._date_fn())

    def _raise_if_cooling(self):
        remaining = self.cooldown_remaining()
        if remaining > 0:
            raise InventoryError("steam_rate_limited", remaining)

    async def _limiter_call(self, method, *args):
        """Run one limiter operation without ever blocking the event loop.

        The database limiter's synchronous work (including waiting out
        lock contention inside its worker thread) goes to a thread; the
        in-memory limiter is O(1) and runs inline, which also keeps its
        check-and-spend step free of suspension points. Either way the
        operation itself stays atomic inside the limiter.
        """
        if isinstance(self._limiter, DbProviderLimiter):
            return await asyncio.to_thread(method, *args)
        return method(*args)

    async def _start_cooldown(self, requested):
        try:
            await self._limiter_call(
                self._limiter.start_cooldown, self._now(), self._date_fn(), requested
            )
        except LimiterUnavailableError:
            # Fail closed: without the shared store we cannot record the
            # cooldown, so report unavailability instead of a rate limit
            # we could not persist.
            raise InventoryError("steam_unavailable", 30) from None

    async def _note_success(self):
        try:
            await self._limiter_call(self._limiter.note_success)
        except LimiterUnavailableError:
            # Best effort: a missed strike reset only lengthens a future
            # cooldown (the safe direction); it must not fail this fetch.
            logger.warning("inventory limiter unavailable while clearing strikes")

    def _slots(self):
        loop = asyncio.get_running_loop()
        if self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(settings.steam_inventory_max_upstream_concurrency)
            self._semaphore_loop = loop
        return self._semaphore

    async def _reserve(self):
        """Spend one daily-budget unit and re-check the cooldown, atomically.

        The check-and-spend is one atomic step inside the limiter (no
        suspension inside it for the in-memory limiter; one guarded
        transaction for the database limiter), and every outbound attempt
        pays here — including ones that then time out. If the shared
        store is unreachable the attempt is denied (fail closed).
        """
        try:
            ok, code, retry_after = await self._limiter_call(
                self._limiter.reserve,
                self._now(),
                self._date_fn(),
                settings.steam_inventory_daily_request_budget,
            )
        except LimiterUnavailableError:
            raise InventoryError("steam_unavailable", 30) from None
        if not ok:
            raise InventoryError(code, retry_after)

    async def _pace(self):
        """Reserve a fetch start at least the interval after the last one.

        Slots are handed out under the limiter's atomic step *before*
        sleeping, so simultaneous starters queue at t, t+interval,
        t+2*interval instead of bunching at the same instant.
        """
        try:
            wait = await self._limiter_call(
                self._limiter.pace_slot,
                self._now(),
                self._date_fn(),
                settings.steam_inventory_min_fetch_interval,
            )
        except LimiterUnavailableError:
            raise InventoryError("steam_unavailable", 30) from None
        if wait > 0:
            await self._sleep(wait)

    async def fetch(self, steam_id):
        """Read every page. Raises when nothing at all could be read."""
        if settings.inventory_provider_state() != "active":
            # Fail closed before any network activity, on every path.
            raise InventoryError("provider_disabled")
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
            await self._pace()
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
        cap = settings.steam_inventory_max_items
        size = settings.steam_inventory_page_size
        cursor = None
        seen = set()
        pages = 0
        total_bytes = 0
        while True:
            try:
                page, size, nbytes = await self._read_page(http, steam_id, cursor, size, deadline)
            except InventoryError as error:
                if not pages:
                    logger.warning("inventory unavailable code=%s", error.code)
                    raise
                result.partial_reason = error.code
                return result, pages
            pages += 1
            total_bytes += nbytes
            overflowed = self._merge(result, page, cap)
            # The per-account cap bounds memory; interest beyond it is a
            # truncation, not a Steam failure. An inventory that ends
            # exactly at the cap is complete: nothing was left out.
            if overflowed or (len(result.assets) >= cap and page.get("more_items")):
                result.partial_reason = "item_limit"
                return result, pages
            # Per-page caps do not bound what 25 pages accumulate into.
            if total_bytes > settings.steam_inventory_max_total_bytes:
                result.partial_reason = "steam_payload_too_large"
                return result, pages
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
    def _merge(result, page, cap=None):
        """Merge one page, bounded. Returns True when assets were left out
        by the item cap (so the inventory is truncated, never silently)."""
        if cap is None:
            cap = settings.steam_inventory_max_items
        overflowed = False
        for asset in page.get("assets", []):
            asset_id = identifier(asset.get("assetid")) if isinstance(asset, dict) else None
            if asset_id is None:
                # Cannot be identified, so it cannot be listed: say so.
                result.partial_reason = "steam_invalid_response"
                continue
            if asset_id in result.assets:
                continue
            if len(result.assets) >= cap:
                # Never hold more than the cap, whatever Steam sent.
                overflowed = True
                continue
            result.assets[asset_id] = asset
        # Distinct descriptions/properties beyond the item cap cannot belong
        # to listed assets; retaining them would bound nothing.
        for item in page.get("descriptions", []):
            if isinstance(item, dict):
                key = (identifier(item.get("classid")), identifier(item.get("instanceid")))
                if key not in result.descriptions and len(result.descriptions) < cap:
                    result.descriptions[key] = item
        for entry in page.get("asset_properties", []):
            if isinstance(entry, dict) and isinstance(entry.get("asset_properties"), list):
                asset_id = identifier(entry.get("assetid"))
                if asset_id is None or asset_id in result.properties:
                    continue
                if len(result.properties) >= cap:
                    continue
                result.properties[asset_id] = entry["asset_properties"][:128]
        total = page.get("total_inventory_count")
        if isinstance(total, int) and not isinstance(total, bool):
            result.reported_count = total
        return overflowed

    async def _read_page(self, http, steam_id, cursor, size, deadline):
        """Return ``(page, size)``. ``size`` shrinks when Steam fails on large pages."""
        error = InventoryError("steam_timeout")
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                # Exponential backoff with full jitter on the second half.
                await self._sleep(2 ** (attempt - 1) * (0.5 + random.random() / 2))
                size = max(MIN_PAGE_SIZE, size // 2)
            budget = min(REQUEST_TIMEOUT, deadline - self._now())
            if budget <= 0:
                raise InventoryError("steam_timeout")
            # Cooldown re-check + atomic budget spend, immediately before
            # sending: another account's 429 while this waited is honoured,
            # and this attempt counts even if it times out below.
            await self._reserve()
            params = {"l": "english", "count": size}
            if cursor:
                params["start_assetid"] = cursor
            try:
                status, headers, content, _overflowed = await asyncio.wait_for(
                    self._send_bounded(
                        http,
                        http.build_request(
                            method="GET",
                            url=INVENTORY_URL.format(steam_id=steam_id),
                            params=params,
                            timeout=budget,
                        ),
                        settings.steam_inventory_max_page_bytes,
                    ),
                    budget,
                )
            except (httpx.TimeoutException, TimeoutError):
                error = InventoryError("steam_timeout")
                continue
            except httpx.HTTPError:
                error = InventoryError("steam_unavailable")
                continue
            requested_wait = _requested_wait(headers)
            if status == 429:
                await self._start_cooldown(requested_wait)
                raise InventoryError("steam_rate_limited", self.cooldown_remaining())
            if status in (401, 403):
                # 403 + JSON ``null`` is the recorded private-inventory reply.
                # Anything else is a refusal Steam did not explain: an edge
                # block must not be reported as a private inventory.
                if _confirmed_private(content):
                    raise InventoryError("inventory_private")
                raise InventoryError("inventory_refused_unknown")
            if status >= 500 and requested_wait and requested_wait > MAX_INLINE_WAIT:
                raise InventoryError("steam_unavailable", requested_wait)
            if status >= 500 or status == 400:
                error = InventoryError("steam_unavailable")
                if requested_wait:
                    await self._sleep(requested_wait)
                continue
            if status != 200:
                raise InventoryError("steam_invalid_response")
            page = await asyncio.to_thread(_parse_page, content)
            await self._note_success()
            return page, size, len(content)
        raise error

    async def _send_bounded(self, http, request, byte_cap):
        """``(status, headers, body, overflowed)`` with a hard byte cap.

        Streaming read for *every* status, so an oversized or hostile body
        is cut off instead of buffered whole. A 200 that overflows is
        rejected; a non-200 that overflows returns an empty body with
        ``overflowed`` set — it cannot be mistaken for the small reply
        some statuses are identified by (e.g. the 403 ``null``), while
        headers such as Retry-After still describe the failure honestly.
        """
        response = await http.send(request, stream=True)
        try:
            status = response.status_code
            headers = response.headers
            chunks = []
            size = 0
            overflowed = False
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > byte_cap:
                    overflowed = True
                    break
                chunks.append(chunk)
            if overflowed:
                if status == 200:
                    raise InventoryError("steam_payload_too_large")
                return status, headers, b"", True
            return status, headers, b"".join(chunks), False
        finally:
            await response.aclose()
