import asyncio
import time
from copy import deepcopy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from fastapi import HTTPException

from app.core.config import settings

MAX_CACHE_ENTRIES = 500
DEFAULT_MAX_CONCURRENT = 8


def default_ttl(path):
    """Cache lifetime per FACEIT resource type (seconds).

    Match resources get short defaults because a match may be upcoming or
    live when first fetched. Callers that *know* a match is finished (the
    history enricher, which checks the item status) pass an explicit long
    TTL for its immutable statistics instead.
    """
    normalized = "/" + path.strip("/")
    if normalized.startswith("/matches/") and normalized.endswith("/stats"):
        return 60
    if normalized.startswith("/matches/"):
        return 120
    if "/stats/" in normalized:
        return 120
    return 60


def _parse_retry_after(raw):
    """Seconds from a Retry-After header (delta-seconds or HTTP-date)."""
    raw = raw.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (moment - datetime.now(timezone.utc)).total_seconds()


def _retry_delay(response, attempt):
    """Bounded wait before retrying a 429/5xx: honor Retry-After when the
    provider sends a parseable one (clamped to 30s), otherwise exponential
    backoff from 0.2s."""
    raw = response.headers.get("Retry-After")
    if raw:
        delay = _parse_retry_after(raw)
        if delay is not None:
            return min(max(delay, 0.0), 30.0)
    return 0.2 * 2**attempt


class FaceitClient:
    """FACEIT Data API client with caching, request coalescing and bounds.

    * Successful GETs are cached per path+params (see ``default_ttl``).
    * Concurrent identical GETs share one upstream request (shielded, so one
      caller's cancellation cannot abort the shared fetch for the others).
    * At most ``max_concurrent`` upstream requests run at once, keeping the
      server key well inside any account quota; 429/5xx still retry with
      backoff and honor ``Retry-After``.
    * Errors are never cached and surface as generic HTTPExceptions that
      cannot contain the Authorization header or request details.
    """

    def __init__(self, key=None, transport=None, max_concurrent=DEFAULT_MAX_CONCURRENT):
        self.key = settings.faceit_api_key if key is None else key
        self.transport = transport
        self.max_concurrent = max_concurrent
        self.cache = {}
        self._inflight = {}
        self._inflight_loop = None
        self._semaphore = None
        self._semaphore_loop = None

    def _loop_state(self, loop):
        # Tasks/semaphores bind to a loop; reset when the running loop
        # changes (tests spin up fresh loops, production uses one).
        if self._inflight_loop is not loop:
            self._inflight.clear()
            self._inflight_loop = loop
        if self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self.max_concurrent)
            self._semaphore_loop = loop
        return self._semaphore

    async def get(self, path, params=None, ttl=None):
        if not self.key:
            raise HTTPException(503, "FACEIT is not configured")
        cache_key = (path, tuple(sorted((params or {}).items())))
        cached = self.cache.get(cache_key)
        if cached and cached[0] > time.monotonic():
            return deepcopy(cached[1])
        loop = asyncio.get_running_loop()
        self._loop_state(loop)
        task = self._inflight.get(cache_key)
        if task is None:
            task = loop.create_task(
                self._fetch(cache_key, path, params, ttl)
            )
            self._inflight[cache_key] = task

            def _forget(done, key=cache_key, loop_ref=loop):
                if self._inflight_loop is loop_ref and self._inflight.get(key) is done:
                    del self._inflight[key]
                # Retrieve the exception even if every waiter was cancelled,
                # so the loop never logs "exception was never retrieved".
                # Awaiters still receive it when they await the task.
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(_forget)
        result = await asyncio.shield(task)
        return deepcopy(result)

    async def _fetch(self, cache_key, path, params, ttl):
        semaphore = self._loop_state(asyncio.get_running_loop())
        async with semaphore:
            async with httpx.AsyncClient(
                base_url="https://open.faceit.com/data/v4/",
                headers={"Authorization": f"Bearer {self.key}"},
                timeout=10,
                transport=self.transport,
            ) as client:
                for attempt in range(3):
                    try:
                        response = await client.get(path, params=params)
                    except httpx.HTTPError:
                        if attempt == 2:
                            raise HTTPException(
                                502, "FACEIT is unreachable"
                            ) from None
                        await asyncio.sleep(0.2 * 2**attempt)
                        continue
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < 2:
                            await asyncio.sleep(_retry_delay(response, attempt))
                            continue
                        raise HTTPException(
                            503, "FACEIT temporarily unavailable; retry later"
                        )
                    if response.status_code == 404:
                        raise HTTPException(404, "FACEIT record not found")
                    if response.is_error:
                        raise HTTPException(502, "FACEIT rejected the request")
                    try:
                        data = response.json()
                    except ValueError:
                        raise HTTPException(502, "Invalid FACEIT response") from None
                    if not isinstance(data, dict):
                        raise HTTPException(502, "Invalid FACEIT response")
                    self._store(cache_key, data, ttl if ttl is not None else default_ttl(path))
                    return data

    def _store(self, cache_key, data, ttl):
        now = time.monotonic()
        if ttl > 0:
            # Prune expired entries first, then evict oldest beyond the cap
            # instead of clearing the whole cache on overflow.
            for key in [k for k, (exp, _) in self.cache.items() if exp <= now]:
                del self.cache[key]
            while len(self.cache) >= MAX_CACHE_ENTRIES:
                oldest = next(iter(self.cache))
                del self.cache[oldest]
            self.cache[cache_key] = (now + ttl, data)


faceit = FaceitClient()
