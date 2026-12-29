"""Typed error hierarchy for the market pricing engine.

Every failure the engine can report carries a stable ``code`` (machine
readable), a human ``detail`` and an HTTP status, so clients never have to
parse prose and the API never has to invent an error shape. ``retry_after`` is
set only when waiting really helps (provider quota/cooldown).
"""


class MarketError(Exception):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status_code: int = 503,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code
        self.retry_after = retry_after

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"MarketError(code={self.code!r}, status={self.status_code})"


# Codes the API can emit, with the status they carry. Kept in one place so the
# docs, the OpenAPI contract and the tests cannot drift apart.
CODES = {
    "provider_disabled": 503,
    "provider_unauthorized": 503,
    "provider_misconfigured": 503,
    "provider_invalid_response": 502,
    "provider_empty_response": 502,
    "provider_payload_too_large": 502,
    "provider_currency_mismatch": 502,
    "provider_rate_limited": 503,
    "provider_pacing": 503,
    "provider_unavailable": 503,
    "provider_timeout": 503,
    "provider_encoding_unsupported": 502,
    "provider_decoder_unavailable": 500,
    "limiter_unavailable": 503,
    "cache_unavailable": 503,
    "unsupported_currency": 400,
    "invalid_skin_key": 400,
    "invalid_request": 400,
    "api_rate_limited": 429,
    "payload_too_large": 413,
}
