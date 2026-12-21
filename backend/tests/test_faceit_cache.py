"""FACEIT client efficiency: coalescing, TTLs, bounds, and error hygiene."""

import asyncio
import logging

import httpx
import pytest
from fastapi import HTTPException

from app.services.faceit.client import (
    INCOMPLETE_STATS_TTL,
    MAX_CACHE_ENTRIES,
    FaceitClient,
    default_ttl,
    match_stats_complete,
)
from app.services.faceit import matches

KEY = "faceit-secret-key-for-test"


@pytest.mark.asyncio
async def test_concurrent_identical_gets_share_one_upstream_call():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"player_id": "x"})

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    first, second, third = await asyncio.gather(
        client.get("players/x"),
        client.get("players/x"),
        client.get("players/x"),
    )
    assert len(calls) == 1
    assert first == second == third == {"player_id": "x"}
    first["player_id"] = "mutated"
    assert second["player_id"] == "x"


def test_default_ttl_by_resource_type():
    assert default_ttl("matches/m1/stats") == 60
    assert default_ttl("matches/m1") == 120
    assert default_ttl("players/p1/stats/cs2") == 120
    assert default_ttl("players/p1/history") == 60
    assert default_ttl("players/p1") == 60


@pytest.mark.asyncio
async def test_explicit_ttl_zero_disables_storing():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"n": len(calls)})

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    assert await client.get("players/x", ttl=60) == {"n": 1}
    assert await client.get("players/x", ttl=60) == {"n": 1}
    # ttl=0 means "do not store": an uncached path refetches every time.
    assert await client.get("players/y", ttl=0) == {"n": 2}
    assert await client.get("players/y", ttl=0) == {"n": 3}


@pytest.mark.asyncio
async def test_cache_is_bounded_and_evicts_oldest():
    client = FaceitClient(
        KEY, httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    for i in range(MAX_CACHE_ENTRIES + 5):
        await client.get(f"players/p{i}")
    assert len(client.cache) <= MAX_CACHE_ENTRIES
    assert ("players/p0", ()) not in client.cache


class CountingTransport(httpx.AsyncBaseTransport):
    def __init__(self):
        self.active = 0
        self.max_active = 0

    async def handle_async_request(self, request):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return httpx.Response(200, json={"ok": True}, request=request)


@pytest.mark.asyncio
async def test_upstream_concurrency_is_bounded():
    transport = CountingTransport()
    client = FaceitClient(KEY, transport, max_concurrent=4)
    await asyncio.gather(
        *(client.get(f"players/p{i}") for i in range(16))
    )
    assert 1 < transport.max_active <= 4


@pytest.mark.asyncio
async def test_transport_errors_do_not_leak_credentials(caplog):
    def handler(request):
        raise httpx.ConnectError(f"Bearer {KEY}", request=request)

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(HTTPException) as error:
            await client.get("players/x")
    assert error.value.status_code == 502
    assert KEY not in error.value.detail
    assert KEY not in caplog.text


@pytest.mark.asyncio
async def test_non_request_http_errors_are_generic():
    def handler(request):
        raise httpx.UnsupportedProtocol(f"scheme for Bearer {KEY}")

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    with pytest.raises(HTTPException) as error:
        await client.get("players/x")
    assert error.value.status_code == 502
    assert KEY not in error.value.detail


@pytest.mark.asyncio
async def test_history_maps_dedupes_and_skips_unfinished(monkeypatch):
    calls = []

    async def match_stats(match_id, ttl=None):
        calls.append((match_id, ttl))
        if match_id == "m3":
            raise HTTPException(404, "not found")
        return {"rounds": [{"round_stats": {"Map": "de_inferno"}}]}

    monkeypatch.setattr(matches, "statistics", match_stats)
    result = await matches.history_maps(
        [
            {"match_id": "m1", "status": "FINISHED"},
            {"match_id": "m1", "status": "FINISHED"},
            {"match_id": "m2", "status": "CANCELLED"},
            {"match_id": "m3", "status": "FINISHED"},
        ]
    )
    assert result == {"m1": "de_inferno"}
    assert sorted(calls) == [("m1", 3600), ("m3", 3600)]


@pytest.mark.asyncio
async def test_cancelling_one_caller_keeps_shared_fetch_alive():
    class SlowTransport(httpx.AsyncBaseTransport):
        def __init__(self):
            self.calls = 0

        async def handle_async_request(self, request):
            self.calls += 1
            await asyncio.sleep(0.2)
            return httpx.Response(200, json={"ok": True}, request=request)

    transport = SlowTransport()
    client = FaceitClient(KEY, transport)
    survivor = asyncio.create_task(client.get("players/x"))
    cancelled = asyncio.create_task(client.get("players/x"))
    await asyncio.sleep(0.05)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert await survivor == {"ok": True}
    assert transport.calls == 1


@pytest.mark.asyncio
async def test_shared_failure_clears_inflight_and_next_call_retries():
    attempts = []

    def handler(request):
        attempts.append(1)
        if len(attempts) <= 3:
            return httpx.Response(500, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json={"recovered": True})

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    results = await asyncio.gather(
        client.get("players/x"),
        client.get("players/x"),
        return_exceptions=True,
    )
    assert all(
        isinstance(r, HTTPException) and r.status_code == 503 for r in results
    )
    assert await client.get("players/x") == {"recovered": True}


def test_retry_delay_parses_delta_seconds_and_http_date():
    import httpx as _httpx
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    from app.services.faceit.client import _retry_delay

    def resp(headers):
        return _httpx.Response(429, headers=headers)

    assert _retry_delay(resp({"Retry-After": "5"}), 0) == 5
    # Uncapped here: the fetch loop refuses to wait out delays beyond
    # MAX_RETRY_WAIT (see _fetch) instead of clamping and retrying early.
    assert _retry_delay(resp({"Retry-After": "120"}), 0) == 120
    assert _retry_delay(resp({}), 0) == 0.2
    assert _retry_delay(resp({}), 1) == 0.4
    assert _retry_delay(resp({"Retry-After": "not-a-date"}), 0) == 0.2

    future = format_datetime(
        datetime.now(timezone.utc) + timedelta(seconds=3), usegmt=True
    )
    delay = _retry_delay(resp({"Retry-After": future}), 0)
    assert 1.5 < delay <= 3.0

    past = format_datetime(
        datetime.now(timezone.utc) - timedelta(seconds=30), usegmt=True
    )
    assert _retry_delay(resp({"Retry-After": past}), 0) == 0.0


@pytest.mark.asyncio
async def test_http_date_retry_after_is_honored():
    import time
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            when = format_datetime(
                datetime.now(timezone.utc) + timedelta(seconds=2), usegmt=True
            )
            return httpx.Response(429, headers={"Retry-After": when}, json={})
        return httpx.Response(200, json={"ok": True})

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    start = time.monotonic()
    assert await client.get("players/x") == {"ok": True}
    assert time.monotonic() - start >= 1.0
    assert len(calls) == 2


COMPLETE_STATS = {
    "rounds": [
        {
            "round_stats": {"Map": "de_inferno"},
            "teams": [
                {"players": [{"player_id": "p1", "player_stats": {"Kills": "3"}}]},
                {"players": [{"player_id": "p2", "player_stats": {"Kills": "1"}}]},
            ],
        }
    ]
}
# One team fully published, the other still empty: partially published.
PARTIAL_STATS = {
    "rounds": [
        {
            "round_stats": {"Map": "de_inferno"},
            "teams": [
                {"players": [{"player_id": "p1", "player_stats": {"Kills": "3"}}]},
                {"players": []},
            ],
        }
    ]
}
INCOMPLETE_STATS = {"rounds": []}


class FakeClock:
    """Deterministic monotonic clock for cooldown/expiry tests."""

    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


def _cached_ttl(client, path):
    import time as _time

    expiry, _data = client.cache[(path, ())]
    return expiry - _time.monotonic()


def test_match_stats_complete_predicate():
    assert match_stats_complete(COMPLETE_STATS)
    assert not match_stats_complete(INCOMPLETE_STATS)
    assert not match_stats_complete({})
    assert not match_stats_complete({"rounds": "nope"})
    assert not match_stats_complete(None)
    # Round without a named map: publishing still in progress.
    assert not match_stats_complete(
        {"rounds": [{"round_stats": {}, "teams": [{"players": [{}]}]}]}
    )
    # Round without any players yet.
    assert not match_stats_complete(
        {"rounds": [{"round_stats": {"Map": "de_x"}, "teams": [{"players": []}]}]}
    )
    # One incomplete round among complete ones is still incomplete.
    mixed = {
        "rounds": [
            COMPLETE_STATS["rounds"][0],
            {"round_stats": {"Map": "de_x"}, "teams": []},
        ]
    }
    assert not match_stats_complete(mixed)
    # Round-trip regression (R3-F02): one populated team + one empty team
    # is partially published, NOT complete.
    assert not match_stats_complete(PARTIAL_STATS)
    # Every team populated but a player missing player_stats: incomplete.
    assert not match_stats_complete(
        {
            "rounds": [
                {
                    "round_stats": {"Map": "de_inferno"},
                    "teams": [
                        {"players": [{"player_id": "p1"}]},
                        {
                            "players": [
                                {"player_id": "p2", "player_stats": {"Kills": "1"}}
                            ]
                        },
                    ],
                }
            ]
        }
    )
    # Empty player_stats dict: still publishing.
    assert not match_stats_complete(
        {
            "rounds": [
                {
                    "round_stats": {"Map": "de_inferno"},
                    "teams": [
                        {"players": [{"player_id": "p1", "player_stats": {}}]}
                    ],
                }
            ]
        }
    )
    # Malformed Map values are not a named map.
    for bad_map in (123, "", "   ", None, ["de_inferno"]):
        assert not match_stats_complete(
            {
                "rounds": [
                    {
                        "round_stats": {"Map": bad_map},
                        "teams": [
                            {
                                "players": [
                                    {
                                        "player_id": "p1",
                                        "player_stats": {"Kills": "1"},
                                    }
                                ]
                            }
                        ],
                    }
                ]
            }
        ), bad_map


@pytest.mark.asyncio
async def test_incomplete_finished_stats_get_short_ttl_then_long_once_complete():
    # A FINISHED match whose statistics are still publishing returns 200
    # with an incomplete payload: it must not be cached for an hour. Once
    # the completed payload appears, the long TTL applies.
    import time as _time

    state = {"complete": False}
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            200, json=COMPLETE_STATS if state["complete"] else INCOMPLETE_STATS
        )

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    first = await client.get("matches/m1/stats", ttl=3600)
    assert first == INCOMPLETE_STATS  # payload still returned to caller
    assert _cached_ttl(client, "matches/m1/stats") <= INCOMPLETE_STATS_TTL + 1

    # Statistics finish publishing; after the short TTL the completed
    # payload is fetched and only then cached long.
    state["complete"] = True
    key = ("matches/m1/stats", ())
    client.cache[key] = (_time.monotonic() - 1, client.cache[key][1])
    assert await client.get("matches/m1/stats", ttl=3600) == COMPLETE_STATS
    assert _cached_ttl(client, "matches/m1/stats") > 3500
    assert await client.get("matches/m1/stats", ttl=3600) == COMPLETE_STATS
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_complete_finished_stats_cached_for_long_ttl():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=COMPLETE_STATS)

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    assert await client.get("matches/m1/stats", ttl=3600) == COMPLETE_STATS
    assert _cached_ttl(client, "matches/m1/stats") > 3500
    assert await client.get("matches/m1/stats", ttl=3600) == COMPLETE_STATS
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_concurrent_short_and_long_ttl_callers_share_short_store_when_incomplete():
    # Short-TTL and long-TTL callers racing on the same cache key share
    # one coalesced fetch; the completeness gate is intrinsic to the
    # resource, so the stored TTL is short no matter which caller started
    # the fetch.
    class SlowTransport(httpx.AsyncBaseTransport):
        def __init__(self):
            self.calls = 0

        async def handle_async_request(self, request):
            self.calls += 1
            await asyncio.sleep(0.15)
            return httpx.Response(200, json=INCOMPLETE_STATS, request=request)

    transport = SlowTransport()
    client = FaceitClient(KEY, transport)
    long_caller = asyncio.create_task(client.get("matches/m1/stats", ttl=3600))
    await asyncio.sleep(0.02)  # long caller starts the fetch first
    short_caller = asyncio.create_task(client.get("matches/m1/stats"))
    results = await asyncio.gather(long_caller, short_caller)
    assert results == [INCOMPLETE_STATS, INCOMPLETE_STATS]
    assert transport.calls == 1
    assert _cached_ttl(client, "matches/m1/stats") <= INCOMPLETE_STATS_TTL + 1


@pytest.mark.asyncio
async def test_retry_after_beyond_max_wait_fails_fast_without_early_retry():
    # Retry-After beyond the inline wait cap: fail fast with a retryable
    # 503 instead of sleeping a clamped 30s and knowingly retrying before
    # the upstream-requested delay. A separate immediate request must
    # also honour the cooldown instead of going upstream again.
    import time as _time

    calls = []
    state = {"limited": True}

    def handler(request):
        calls.append(1)
        if state["limited"]:
            return httpx.Response(429, headers={"Retry-After": "120"}, json={})
        return httpx.Response(200, json={"ok": True})

    clock = FakeClock()
    client = FaceitClient(KEY, httpx.MockTransport(handler), clock=clock)
    start = _time.monotonic()
    with pytest.raises(HTTPException) as error:
        await client.get("players/x")
    assert error.value.status_code == 503
    assert _time.monotonic() - start < 1.0
    assert len(calls) == 1

    # Cooldown active: no second upstream request yet.
    with pytest.raises(HTTPException) as error:
        await client.get("players/x")
    assert error.value.status_code == 503
    assert len(calls) == 1

    clock.advance(121)
    state["limited"] = False
    assert await client.get("players/x") == {"ok": True}
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_partially_published_stats_not_long_cached_then_complete():
    # R3-F02 regression: one populated team + one empty team must not be
    # cached for an hour; once publishing completes, the long TTL applies.
    import time as _time

    state = {"complete": False}
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            200, json=COMPLETE_STATS if state["complete"] else PARTIAL_STATS
        )

    client = FaceitClient(KEY, httpx.MockTransport(handler))
    assert await client.get("matches/m1/stats", ttl=3600) == PARTIAL_STATS
    assert _cached_ttl(client, "matches/m1/stats") <= INCOMPLETE_STATS_TTL + 1

    state["complete"] = True
    key = ("matches/m1/stats", ())
    client.cache[key] = (_time.monotonic() - 1, client.cache[key][1])
    assert await client.get("matches/m1/stats", ttl=3600) == COMPLETE_STATS
    assert _cached_ttl(client, "matches/m1/stats") > 3500
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_cooldown_blocks_subsequent_requests_until_retry_after_passes():
    # R3-F03: after a 429 with Retry-After: 120, separate requests (any
    # path) must not hit upstream again until the delay has passed;
    # a later success clears the cooldown.
    clock = FakeClock()
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "120"}, json={})
        return httpx.Response(200, json={"ok": True})

    client = FaceitClient(KEY, httpx.MockTransport(handler), clock=clock)
    with pytest.raises(HTTPException) as error:
        await client.get("players/x")
    assert error.value.status_code == 503
    assert KEY not in error.value.detail

    with pytest.raises(HTTPException):
        await client.get("players/y")  # different path: still cooling down
    clock.advance(119)
    with pytest.raises(HTTPException):
        await client.get("players/y")
    assert len(calls) == 1

    clock.advance(2)
    assert await client.get("players/y") == {"ok": True}
    assert len(calls) == 2
    # Deadline passed: fresh paths flow again (successes never clear
    # an active cooldown early — see R4 tests below).
    assert await client.get("players/z") == {"ok": True}
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_cooldown_does_not_block_fresh_cached_responses():
    clock = FakeClock()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("players/x"):
            return httpx.Response(429, headers={"Retry-After": "120"}, json={})
        return httpx.Response(200, json={"ok": True})

    client = FaceitClient(KEY, httpx.MockTransport(handler), clock=clock)
    assert await client.get("players/y") == {"ok": True}  # prime cache
    with pytest.raises(HTTPException):
        await client.get("players/x")  # activates the cooldown
    # Fresh cache entries stay usable during the cooldown (no upstream).
    assert await client.get("players/y") == {"ok": True}
    assert sum("players/y" in seen for seen in calls) == 1


@pytest.mark.asyncio
async def test_queued_request_does_not_reach_upstream_after_concurrent_429():
    # R4-F01: with the single upstream slot busy, a second fetch queues on
    # the semaphore. When the running request receives 429 + Retry-After,
    # the queued fetch must recheck after acquiring the semaphore and
    # fail fast — it must never reach upstream during the cooldown.
    clock = FakeClock()
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            calls.append(request.url.path)
            if request.url.path.endswith("players/blocker"):
                entered.set()
                await release.wait()
                return httpx.Response(
                    429, headers={"Retry-After": "120"}, json={}, request=request
                )
            return httpx.Response(200, json={"ok": True}, request=request)

    client = FaceitClient(KEY, Transport(), max_concurrent=1, clock=clock)
    blocker = asyncio.create_task(client.get("players/blocker"))
    await entered.wait()
    queued = asyncio.create_task(client.get("players/queued"))
    await asyncio.sleep(0.05)  # queued fetch is now waiting on the semaphore
    release.set()

    with pytest.raises(HTTPException) as blocker_error:
        await blocker
    assert blocker_error.value.status_code == 503

    with pytest.raises(HTTPException) as queued_error:
        await queued
    assert queued_error.value.status_code == 503
    assert queued_error.value.headers["Retry-After"] == "120"
    assert KEY not in queued_error.value.detail
    # Only the blocker's request ever reached upstream.
    assert len(calls) == 1
    assert not any("queued" in seen for seen in calls)


@pytest.mark.asyncio
async def test_concurrent_success_does_not_clear_another_requests_cooldown():
    # R4-F01: a request that started before a cooldown was established
    # and then succeeds must not clear that cooldown early; the deadline
    # stands until the clock passes it, then requests resume normally.
    clock = FakeClock()
    slow_entered = asyncio.Event()
    slow_release = asyncio.Event()
    calls = []

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            path = request.url.path
            calls.append(path)
            if path.endswith("players/slow-ok"):
                slow_entered.set()
                await slow_release.wait()
                return httpx.Response(200, json={"ok": True}, request=request)
            if path.endswith("players/limited"):
                return httpx.Response(
                    429, headers={"Retry-After": "120"}, json={}, request=request
                )
            return httpx.Response(200, json={"ok": True}, request=request)

    client = FaceitClient(KEY, Transport(), max_concurrent=2, clock=clock)
    slow = asyncio.create_task(client.get("players/slow-ok"))
    await slow_entered.wait()
    with pytest.raises(HTTPException):
        await client.get("players/limited")  # establishes the cooldown
    slow_release.set()
    assert await slow == {"ok": True}  # concurrent success...

    # ...must not have cleared it:
    with pytest.raises(HTTPException) as error:
        await client.get("players/other")
    assert error.value.status_code == 503
    assert error.value.headers["Retry-After"] == "120"
    assert not any("players/other" in seen for seen in calls)

    clock.advance(121)
    assert await client.get("players/other") == {"ok": True}


@pytest.mark.asyncio
async def test_retry_attempt_respects_cooldown_from_concurrent_request():
    # R4-F01: a fetch backing off between retries must recheck the
    # cooldown before its next attempt; a longer cooldown established by
    # another (already in-flight) request in the meantime blocks the
    # retry — it never reaches upstream again.
    clock = FakeClock()
    blocker_entered = asyncio.Event()
    release_blocker = asyncio.Event()
    retry_entered = asyncio.Event()
    calls = []

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            path = request.url.path
            calls.append(path)
            if path.endswith("players/blocker"):
                blocker_entered.set()
                await release_blocker.wait()
                return httpx.Response(
                    429, headers={"Retry-After": "120"}, json={}, request=request
                )
            if path.endswith("players/retry"):
                retry_entered.set()
                return httpx.Response(
                    429, headers={"Retry-After": "1"}, json={}, request=request
                )
            return httpx.Response(200, json={"ok": True}, request=request)

    client = FaceitClient(KEY, Transport(), clock=clock)
    # Blocker is already upstream when the retrying fetch starts.
    blocker = asyncio.create_task(client.get("players/blocker"))
    await blocker_entered.wait()

    retrying = asyncio.create_task(client.get("players/retry"))
    await retry_entered.wait()
    await asyncio.sleep(0.05)  # retrying fetch is now in its ~1s backoff

    # During the backoff, the in-flight blocker receives 429 + RA 120,
    # extending the cooldown far beyond the retrying fetch's own RA 1.
    release_blocker.set()
    with pytest.raises(HTTPException):
        await blocker

    with pytest.raises(HTTPException) as error:
        await retrying
    assert error.value.status_code == 503
    assert error.value.headers["Retry-After"] == "120"
    # The retry attempt never reached upstream.
    assert sum("players/retry" in seen for seen in calls) == 1
