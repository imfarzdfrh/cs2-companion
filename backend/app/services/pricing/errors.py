"""Typed error hierarchy for the market pricing engine."""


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
