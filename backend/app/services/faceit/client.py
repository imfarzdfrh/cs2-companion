import asyncio
import math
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
# Upper bound for the cross-request rate-limit cooldown (see FaceitClient):
# a Retry-After longer than this still blocks new upstream calls up to the
# cap, keeping the process-local cooldown bounded.
COOLDOWN_CAP = 300.0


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
    statistics while FACEIT finishes publishing them (e.g. one team
    populated and the other still empty, or players present without their
    player_stats). Such payloads must not receive the long finished-match
    TTL, or the missing rows would stay missing for an hour. Completeness
    is therefore established conservatively — the long TTL is used only
    when every part of the expected structure is present:

    * a non-empty rounds list;
    * every round has round_stats.Map as a non-empty *string*;
    * every round has a non-empty teams list;
    * every team has a non-empty players list;
    * every player has a non-empty player_stats dict.

    Anything uncertain (missing/malformed values anywhere) is incomplete
    and gets the short TTL; a later request can then pick up the fully
    published payload.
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
        map_name = round_stats.get("Map") if isinstance(round_stats, dict) else None
        if not isinstance(map_name, str) or not map_name.strip():
            return False
        teams = round_.get("teams")
        if not isinstance(teams, list) or not teams:
            return False
        for team in teams:
            if not isinstance(team, dict):
                return False
            players = team.get("players")
            if not isinstance(players, list) or not players:
                return False
            for player in players:
                if not isinstance(player, dict):
                    return False
                player_stats = player.get("player_stats")
                if not isinstance(player_stats, dict) or not player_stats:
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

    def __init__(
        self,
        key=None,
        transport=None,
        max_concurrent=DEFAULT_MAX_CONCURRENT,
        clock=None,
    ):
        self.key = settings.faceit_api_key if key is None else key
        self.transport = transport
        self.max_concurrent = max_concurrent
        # Monotonic clock source; injectable so cooldown/cache expiry can
        # be tested deterministically with a controlled clock.
        self._now = clock if clock is not None else time.monotonic
        self.cache = {}
        self._inflight = {}
        self._inflight_loop = None
        self._semaphore = None
        self._semaphore_loop = None
        # Process-local upstream rate-limit cooldown deadline (in _now()
        # units), or None when no cooldown has been recorded. Set from
        # 429 Retry-After headers so later, separate requests cannot
        # immediately bypass the upstream-requested wait. It is never
        # cleared early by a concurrent success — it simply stops
        # applying once the clock passes it. No distributed state.
        self._cooldown_until = None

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
        if cached and cached[0] > self._now():
            # Fresh cached responses remain available during a cooldown.
            return deepcopy(cached[1])
        loop = asyncio.get_running_loop()
        self._loop_state(loop)
        task = self._inflight.get(cache_key)
        if task is None:
            # Fast path for brand-new fetches: reject while a rate-limit
            # cooldown from an earlier 429 is still active instead of
            # sending an upstream request that would violate Retry-After.
            # (Callers already coalesced onto an in-flight fetch share
            # that fetch's outcome; the fetch itself rechecks the
            # cooldown after acquiring the semaphore, before every
            # upstream attempt — see _fetch. Queued fetches therefore
            # cannot bypass a cooldown established while they waited.)
            self._raise_if_cooling()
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
                    # Recheck after acquiring the semaphore and before
                    # EVERY upstream attempt (first try and retries):
                    # a cooldown established by another concurrent
                    # request while this fetch was queued (or while it
                    # slept between retries) must not be bypassed.
                    self._raise_if_cooling()
                    try:
                        response = await client.get(path, params=params)
                    except httpx.HTTPError:
                        if attempt == 2:
                            raise HTTPException(
                                502, "FACEIT is unreachable"
                            ) from None
                        await asyncio.sleep(0.2 * 2**attempt)
                        continue
                    if response.status_code == 429:
                        self._note_rate_limit(response)
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt < 2:
                            delay = _retry_delay(response, attempt)
                            if delay > MAX_RETRY_WAIT:
                                # Upstream asked us to wait longer than we
                                # ever wait inline. Retrying sooner would
                                # knowingly violate its rate-limit signal,
                                # so surface a retryable 503 now (with the
                                # remaining cooldown as Retry-After); new
                                # requests stay gated until the deadline,
                                # and a later caller refetches after it.
                                raise HTTPException(
                                    503,
                                    "FACEIT temporarily unavailable; retry later",
                                    headers={
                                        "Retry-After": str(
                                            math.ceil(self._cooldown_remaining())
                                        )
                                    },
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
                    # NOTE: do NOT clear the cooldown here. This request
                    # may have started before another request established
                    # an active cooldown via its 429; its success must
                    # not shorten that deadline. The cooldown stands
                    # until the clock passes it (checks compare against
                    # _cooldown_until), at which point requests flow
                    # again normally.
                    self._store(
                        cache_key, data, effective_store_ttl(path, data, ttl)
                    )
                    return data

    def _cooldown_remaining(self):
        """Seconds until the active rate-limit cooldown expires (0 if none)."""
        if self._cooldown_until is None:
            return 0.0
        return max(0.0, self._cooldown_until - self._now())

    def _raise_if_cooling(self):
        """Reject with a generic, retryable 503 while a cooldown is active.

        The response carries Retry-After (whole seconds remaining, capped
        by construction at COOLDOWN_CAP) so callers can schedule their
        own retry instead of guessing. No upstream detail is exposed.
        """
        remaining = self._cooldown_remaining()
        if remaining > 0:
            raise HTTPException(
                503,
                "FACEIT temporarily unavailable; retry later",
                headers={"Retry-After": str(math.ceil(remaining))},
            )

    def _note_rate_limit(self, response):
        """Record a cross-request cooldown from a 429 Retry-After header.

        The delay is taken uncapped from the header (same parsing as the
        in-request retry path) and clamped only by COOLDOWN_CAP, so the
        stored deadline stays bounded. 429s without a parseable
        Retry-After set no cooldown — only the existing in-request
        backoff applies.
        """
        raw = response.headers.get("Retry-After")
        if not raw:
            return
        delay = _parse_retry_after(raw)
        if delay is None:
            return
        until = self._now() + min(max(delay, 0.0), COOLDOWN_CAP)
        if self._cooldown_until is None or until > self._cooldown_until:
            self._cooldown_until = until

    def _store(self, cache_key, data, ttl):
        now = self._now()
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
