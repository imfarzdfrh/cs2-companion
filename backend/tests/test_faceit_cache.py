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
    assert default_ttl("matches/m1/stats") == 3600
    assert default_ttl("matches/m1") == 300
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

    async def match_stats(match_id):
        calls.append(match_id)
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
    assert sorted(calls) == ["m1", "m3"]
