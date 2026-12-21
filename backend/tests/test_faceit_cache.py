"""FACEIT client efficiency: coalescing, TTLs, bounds, and error hygiene."""

import asyncio
import logging

import httpx
import pytest
from fastapi import HTTPException

from app.services.faceit.client import MAX_CACHE_ENTRIES, FaceitClient, default_ttl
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
    assert _retry_delay(resp({"Retry-After": "120"}), 0) == 30  # clamped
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
