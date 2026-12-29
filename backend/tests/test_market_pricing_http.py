"""HTTP integration tests for the Skinport adapter — fixture based, no network.

Every response here is produced in-process by a streaming test transport (the
same code path a real chunked HTTP response takes). No live Skinport request is
made; none is authorized in this phase. Payload shapes follow the documented
``/v1/items`` and ``/v1/sales/history`` schemas: ``market_hash_name`` + optional
``version``, per-item price fields, ``quantity``, Unix ``updated_at``, and
``last_24_hours`` / ``last_7_days`` / ``last_30_days`` / ``last_90_days``
aggregate blocks.
"""

import asyncio
import json
import tracemalloc

import brotli
import httpx
import pytest

from app.services.pricing.errors import MarketError
from app.services.pricing.providers.skinport import (
    SkinportProvider,
    decode_brotli_bounded,
    decode_response_body,
)

ITEMS_PAYLOAD = [
    {
        "market_hash_name": "AK-47 | Aquamarine Revenge (Battle-Scarred)",
        "version": None,
        "currency": "EUR",
        "suggested_price": 26.01,
        "min_price": 22,
        "max_price": 55.18,
        "mean_price": 34.93,
        "median_price": 34.62,
        "quantity": 15,
        "updated_at": 1793785214,
        "item_page": "https://skinport.com/item/ak-47",
        "market_page": "https://skinport.com/market/rifle/ak-47?item=Aquamarine%20Revenge",
    },
    {
        "market_hash_name": "★ Talon Knife | Doppler (Minimal Wear)",
        "version": "Phase 2",
        "currency": "EUR",
        "suggested_price": 2310.87,
        "min_price": None,
        "max_price": None,
        "mean_price": None,
        "median_price": None,
        "quantity": 0,
        "updated_at": 1793785214,
    },
]

SALES_PAYLOAD = [
    {
        "market_hash_name": "Glove Case",
        "version": None,
        "currency": "EUR",
        "last_24_hours": {"min": 5, "max": 6.38, "avg": 5.9, "median": 5.96, "volume": 118},
        "last_7_days": {"min": 4.9, "max": 6.43, "avg": 5.83, "median": 5.8, "volume": 730},
        "last_30_days": None,
        "last_90_days": None,
    }
]


class _BodyStream(httpx.AsyncByteStream):
    """Chunked body, so ``aiter_raw`` behaves like a real provider response."""

    def __init__(self, body: bytes, chunk: int = 65536) -> None:
        self._body = body
        self._chunk = chunk

    async def __aiter__(self):
        for offset in range(0, len(self._body), self._chunk):
            yield self._body[offset : offset + self._chunk]


class StreamingTransport(httpx.AsyncBaseTransport):
    def __init__(self, responder, chunk: int = 65536) -> None:
        self._responder = responder
        self._chunk = chunk

    async def handle_async_request(self, request):
        status, headers, body = self._responder(request)
        return httpx.Response(status, headers=headers, stream=_BodyStream(body, self._chunk))


def brotli_body(payload, *, raw: bytes | None = None) -> bytes:
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    return brotli.compress(body)


def ok(payload=None, *, raw=None, headers=None, status=200):
    merged = {"Content-Encoding": "br"}
    merged.update(headers or {})
    body = brotli_body(payload, raw=raw)

    def responder(request):
        return status, merged, body

    return responder


def make_provider(responder, **kwargs):
    return SkinportProvider(transport=StreamingTransport(responder), **kwargs)


def run(coro):
    return asyncio.run(coro)


class TestValidResponses:
    def test_catalog_from_brotli(self):
        seen = {}

        def responder(request):
            seen["url"] = str(request.url)
            seen["headers"] = dict(request.headers)
            return 200, {"Content-Encoding": "br"}, brotli_body(ITEMS_PAYLOAD)

        snapshot = run(make_provider(responder).fetch_catalog("EUR"))
        assert snapshot.currency == "EUR"
        assert len(snapshot) == 2
        assert list(snapshot.ordered_lower) == sorted(snapshot.ordered_lower)
        point = snapshot.items["AK-47 | Aquamarine Revenge (Battle-Scarred)"]
        assert point.listingMinMinor == 2200
        assert point.suggestedPriceMinor == 2601
        assert point.sourceUpdatedAt is not None
        # Documented request shape: app_id=730, currency, tradable=0.
        assert "app_id=730" in seen["url"]
        assert "currency=EUR" in seen["url"]
        assert "tradable=0" in seen["url"]
        # Skinport answers 406 without br.
        assert seen["headers"]["accept-encoding"] == "br"
        assert seen["headers"]["user-agent"].startswith("CS2Companion/")

    def test_sales_history_from_brotli(self):
        def responder(request):
            assert "/sales/history" in str(request.url)
            assert "currency=EUR" in str(request.url)
            return 200, {"Content-Encoding": "br"}, brotli_body(SALES_PAYLOAD)

        snapshot = run(make_provider(responder).fetch_sales_history("EUR"))
        record = snapshot.items["Glove Case"]
        assert record.isAggregatedOnly is True
        assert record.last24Hours.medianMinor == 596
        assert record.last7Days.volume == 730

    def test_basic_auth_only_when_both_credentials_present(self):
        seen = {}

        def responder(request):
            seen["auth"] = request.headers.get("Authorization")
            return 200, {"Content-Encoding": "br"}, brotli_body(ITEMS_PAYLOAD)

        run(make_provider(responder, client_id="id", client_secret="secret").fetch_catalog())
        assert seen["auth"].startswith("Basic ")
        run(make_provider(responder, client_id="id").fetch_catalog())
        assert seen["auth"] is None

    def test_decimal_json_parsing_keeps_cent_precision(self):
        """Money is parsed as Decimal, not binary float."""
        body = json.dumps(
            [
                {
                    "market_hash_name": "Glove Case",
                    "currency": "EUR",
                    "suggested_price": 26.010000000000002,
                    "min_price": 19.995,
                }
            ]
        ).encode()

        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli.compress(body)

        point = run(make_provider(responder).fetch_catalog()).items["Glove Case"]
        assert point.suggestedPriceMinor == 2601
        assert point.listingMinMinor == 2000

    def test_identity_encoding_without_compression(self):
        def responder(request):
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps(ITEMS_PAYLOAD).encode(),
            )

        assert len(run(make_provider(responder).fetch_catalog())) == 2

    def test_body_arriving_in_small_chunks(self):
        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli_body(ITEMS_PAYLOAD)

        provider = SkinportProvider(transport=StreamingTransport(responder, chunk=7))
        assert len(run(provider.fetch_catalog())) == 2


class TestCompressionHardening:
    def test_corrupted_brotli_is_rejected(self):
        def responder(request):
            return 200, {"Content-Encoding": "br"}, b"\x1b\x00not-brotli-at-all"

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_invalid_response"

    def test_incomplete_brotli_stream_is_rejected(self):
        """A truncated stream must never parse as if it were complete."""
        compressed = brotli_body(ITEMS_PAYLOAD)

        def responder(request):
            return 200, {"Content-Encoding": "br"}, compressed[:-4]

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_invalid_response"

    def test_trailing_data_after_stream_is_rejected(self):
        compressed = brotli_body(ITEMS_PAYLOAD) + b"junk"

        def responder(request):
            return 200, {"Content-Encoding": "br"}, compressed

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_invalid_response"

    def test_compressed_size_cap(self):
        compressed = brotli_body(ITEMS_PAYLOAD)

        def responder(request):
            return 200, {"Content-Encoding": "br"}, compressed

        with pytest.raises(MarketError) as exc:
            run(
                make_provider(
                    responder, max_compressed_bytes=len(compressed) - 1
                ).fetch_catalog()
            )
        assert exc.value.code == "provider_payload_too_large"

    def test_decompressed_size_cap_and_bomb(self):
        """A tiny compressed bomb is rejected once the ceiling is crossed."""
        bomb = b"A" * (8 * 1024 * 1024)

        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli.compress(bomb)

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder, max_decompressed_bytes=1024 * 1024).fetch_catalog())
        assert exc.value.code == "provider_payload_too_large"

    def test_bomb_memory_accumulation_is_bounded(self):
        """The output buffer is checked before every extend and aborts at the cap.

        The Python Brotli binding emits a whole ``process()`` output at once, so
        one call's transient allocation cannot be capped in-process; what this
        pins down is that nothing is *accumulated* past the ceiling. See the
        residual-risk note in docs/PHASE03_1_MARKET_PRICING.md.
        """
        bomb = b"B" * (8 * 1024 * 1024)
        compressed = brotli.compress(bomb)
        limit = 1024 * 1024

        tracemalloc.start()
        with pytest.raises(MarketError):
            decode_brotli_bounded(compressed, limit)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Proportional to one decoded fixture, far below unbounded accumulation.
        assert peak < 4 * len(bomb)

    def test_unsupported_content_encodings_are_rejected(self):
        for encoding in ("gzip", "deflate", "zstd", "br, gzip", "invalid"):
            with pytest.raises(MarketError) as exc:
                decode_response_body(b"{}", encoding, max_decompressed_bytes=1024)
            assert exc.value.code == "provider_encoding_unsupported"

        def responder(request):
            return 200, {"Content-Encoding": "gzip"}, b"{}"

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_encoding_unsupported"


class TestFailureHandling:
    def test_rate_limit_respects_retry_after(self):
        def responder(request):
            return 429, {"Retry-After": "900"}, b""

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_rate_limited"
        assert exc.value.retry_after == 900

    def test_rate_limit_floor_is_five_and_a_half_minutes(self):
        def responder(request):
            return 429, {"Retry-After": "1"}, b""

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_rate_limited"
        assert exc.value.retry_after >= 330

    def test_rate_limit_without_or_with_bogus_retry_after(self):
        for headers in ({}, {"Retry-After": "soon"}):
            def responder(request, headers=headers):
                return 429, headers, b""

            with pytest.raises(MarketError) as exc:
                run(make_provider(responder).fetch_catalog())
            assert exc.value.retry_after >= 330

    def test_server_errors_are_reported_as_unavailable(self):
        for status in (400, 406, 500, 503):
            def responder(request, status=status):
                return status, {}, b""

            with pytest.raises(MarketError) as exc:
                run(make_provider(responder).fetch_catalog())
            assert exc.value.code == "provider_unavailable"
            assert exc.value.status_code == 503

    def test_timeouts(self):
        def responder(request):
            raise httpx.ConnectTimeout("too slow")

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_timeout"

    def test_transport_failures(self):
        def responder(request):
            raise httpx.ConnectError("network down")

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_unavailable"

    def test_timeout_during_body_stream(self):
        class _SlowStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"partial"
                raise httpx.ReadTimeout("stalled")

        class _Transport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                return httpx.Response(
                    200, headers={"Content-Encoding": "br"}, stream=_SlowStream()
                )

        provider = SkinportProvider(transport=_Transport())
        with pytest.raises(MarketError) as exc:
            run(provider.fetch_catalog())
        assert exc.value.code == "provider_timeout"

    def test_malformed_json(self):
        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli.compress(b"{not json")

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog())
        assert exc.value.code == "provider_invalid_response"

    def test_unexpected_structures(self):
        cases = [
            ({"items": []}, "provider_invalid_response"),
            ([], "provider_empty_response"),
            (["string"], "provider_empty_response"),
            ([{"no_name": 1}], "provider_empty_response"),
            ([{"market_hash_name": 5}], "provider_empty_response"),
        ]
        for payload, expected in cases:
            def responder(request, payload=payload):
                return 200, {"Content-Encoding": "br"}, brotli_body(payload)

            with pytest.raises(MarketError) as exc:
                run(make_provider(responder).fetch_catalog())
            assert exc.value.code == expected, payload

    def test_currency_mismatch(self):
        payload = [{**ITEMS_PAYLOAD[0], "currency": "USD"}]

        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli_body(payload)

        with pytest.raises(MarketError) as exc:
            run(make_provider(responder).fetch_catalog("EUR"))
        assert exc.value.code == "provider_currency_mismatch"

    def test_missing_price_fields_stay_none(self):
        payload = [{"market_hash_name": "Glove Case", "currency": "EUR", "quantity": None}]

        point = run(make_provider(ok(payload)).fetch_catalog()).items["Glove Case"]
        assert point.listingMinMinor is None
        assert point.listingMaxMinor is None
        assert point.suggestedPriceMinor is None
        assert point.quantity is None

    def test_oversized_numbers_do_not_raise(self):
        """BIGINT/huge-exponent values are dropped, never raised."""
        body = (
            b'[{"market_hash_name":"Glove Case","currency":"EUR",'
            b'"suggested_price":1e400,"min_price":123456789012345678901234567890,'
            b'"max_price":1e30}]'
        )

        def responder(request):
            return 200, {"Content-Encoding": "br"}, brotli.compress(body)

        point = run(make_provider(responder).fetch_catalog()).items["Glove Case"]
        assert point.suggestedPriceMinor is None
        assert point.listingMinMinor is None
        assert point.listingMaxMinor is None

    def test_provider_urls_are_not_forwarded_unvalidated(self):
        payload = [
            {
                "market_hash_name": "Glove Case",
                "currency": "EUR",
                "item_page": "javascript:alert(document.cookie)",
                "market_page": "https://attacker.example/market",
            }
        ]

        point = run(make_provider(ok(payload)).fetch_catalog()).items["Glove Case"]
        assert point.itemPage is None
        assert point.marketPage is None

    def test_sales_payload_with_unexpected_period_shapes(self):
        payload = [
            {
                "market_hash_name": "Glove Case",
                "currency": "EUR",
                "last_24_hours": "nonsense",
                "last_7_days": {"median": "abc", "volume": -4},
            }
        ]

        record = run(make_provider(ok(payload)).fetch_sales_history()).items["Glove Case"]
        assert record.last24Hours is None
        assert record.last7Days.medianMinor is None
        assert record.last7Days.volume is None
