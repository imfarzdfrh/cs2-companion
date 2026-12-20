import asyncio
import time
from copy import deepcopy

import httpx
from fastapi import HTTPException

from app.core.config import settings

MAX_CACHE_ENTRIES = 500
DEFAULT_MAX_CONCURRENT = 8


def default_ttl(path):
    """Cache lifetime per FACEIT resource type (seconds).

    Finished-match statistics never change, so history enrichment can reuse
    them for an hour instead of re-fetching per page load. Everything that
    reflects live player state stays short-lived.
    """
    normalized = "/" + path.strip("/")
    if normalized.startswith("/matches/") and normalized.endswith("/stats"):
        return 3600
    if normalized.startswith("/matches/"):
        return 300
    if "/stats/" in normalized:
        return 120
    return 60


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
                            try:
                                delay = min(
                                    float(response.headers.get("Retry-After", "0.2")), 2
                                )
                            except ValueError:
                                delay = 0.2
                            await asyncio.sleep(max(0, delay) * 2**attempt)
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
