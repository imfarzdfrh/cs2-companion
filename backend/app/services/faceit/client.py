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
# Longest Retry-After we are willing to actually wait out inside one
# request. If upstream asks for longer, fail fast with 503 instead of
# knowingly retrying early (which would just earn another 429) or tying
# up a request slot for minutes: the caller can retry after the delay.
MAX_RETRY_WAIT = 30.0
# Matches whose statistics are not yet complete are cached at most this
# long, even when the caller asked for the finished-match TTL.
INCOMPLETE_STATS_TTL = 60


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


def _is_match_stats_path(path):
    normalized = "/" + path.strip("/")
    return normalized.startswith("/matches/") and normalized.endswith("/stats")


def match_stats_complete(data):
    """True when a match-statistics payload is complete enough to be
    treated as immutable.

    A FINISHED match can transiently return HTTP 200 with empty or partial
    statistics while FACEIT finishes publishing them. Such payloads must
    not receive the long finished-match TTL, or the map/rows would stay
    missing for an hour. Completeness here means: a non-empty rounds list
    where every round has a named map (round_stats.Map), a teams list, and
    at least one team carrying players.
    """
    if not isinstance(data, dict):
        return False
    rounds = data.get("rounds")
    if not isinstance(rounds, list) or not rounds:
        return False
    for round_ in rounds:
        if not isinstance(round_, dict):
            return False
        round_stats = round_.get("round_stats")
        if not isinstance(round_stats, dict) or not str(
            round_stats.get("Map") or ""
        ).strip():
            return False
        teams = round_.get("teams")
        if not isinstance(teams, list) or not teams:
            return False
        if not any(
            isinstance(team, dict)
            and isinstance(team.get("players"), list)
            and team["players"]
            for team in teams
        ):
            return False
    return True


def effective_store_ttl(path, data, requested_ttl):
    """TTL to actually store under, after the completeness gate.

    The gate is intrinsic to the resource (match statistics), so it holds
    identically for the caller that started a coalesced fetch and for any
    concurrent short/long-TTL caller that joined it: incomplete match
    statistics are capped at INCOMPLETE_STATS_TTL regardless of the TTL
    any caller requested. Complete payloads keep the requested TTL.
    """
    ttl = requested_ttl if requested_ttl is not None else default_ttl(path)
    if _is_match_stats_path(path) and not match_stats_complete(data):
        ttl = min(ttl, INCOMPLETE_STATS_TTL)
    return ttl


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
    """Wait before the next retry attempt: the provider's Retry-After when
    parseable (delta-seconds or HTTP-date, returned uncapped — the caller
    decides whether waiting it out is acceptable), otherwise exponential
    backoff from 0.2s."""
    raw = response.headers.get("Retry-After")
    if raw:
        delay = _parse_retry_after(raw)
        if delay is not None:
            return max(delay, 0.0)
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
                            delay = _retry_delay(response, attempt)
                            if delay > MAX_RETRY_WAIT:
                                # Upstream asked us to wait longer than we
                                # ever wait inline. Retrying sooner would
                                # knowingly violate its rate-limit signal,
                                # so surface a retryable 503 now; a later
                                # caller request (after the delay) refetches.
                                raise HTTPException(
                                    503,
                                    "FACEIT temporarily unavailable; retry later",
                                )
                            await asyncio.sleep(delay)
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
                    self._store(
                        cache_key, data, effective_store_ttl(path, data, ttl)
                    )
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
