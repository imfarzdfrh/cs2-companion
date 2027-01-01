from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Provider adapters this build implements. An unset/unknown value must never
# be able to describe itself as an active provider (fail closed).
MARKET_PRICING_PROVIDERS = frozenset({"skinport", "cs2cap"})
# Currencies the market engine understands (Skinport documents 16; this
# application only implements the ones its contracts cover).
MARKET_SUPPORTED_CURRENCIES = frozenset({"EUR", "USD", "GBP"})


class Settings(BaseSettings):
    database_url: str = "sqlite:///./companion.db"
    faceit_api_key: str = ""
    steam_api_key: str = ""
    faceit_webhook_secret: str = ""
    app_base_url: str = "http://localhost:8000"
    mobile_url: str = "http://localhost:3000"
    secure_cookies: bool = False
    # Phase 02-B M1: device pairing / device-token auth. Disabled by
    # default; every /v1/devices/* route returns 404 while off.
    detector_devices_enabled: bool = False
    # Phase 02-B M2 (reserved, not implemented in M1): detector event
    # ingestion. Disabled by default.
    detector_ingestion_enabled: bool = False
    # Inventory provider. FAIL CLOSED: the reader for Steam's Community
    # inventory page (steamcommunity.com/inventory/{steamid}/730/2) is not
    # part of the documented Steam Web API and is subject to the Steam
    # Subscriber Agreement's automation rules. Both flags below must be set
    # by the deployment owner before any upstream request is made; a private
    # deployment or this being your own server does not by itself constitute
    # authorization. See docs/PROVIDERS.md before enabling either flag.
    steam_inventory_provider_enabled: bool = False
    steam_inventory_provider_authorized: bool = False
    # Deployment shape. The cache and in-flight retrievals are process-local,
    # so the provider only activates with one declared worker — there is no
    # opt-out. Budget/cooldown/pacing additionally live in the shared
    # database limiter (provider_limiter.DbProviderLimiter), so replicas
    # sharing one database cannot bypass them either; replicas with
    # separate databases remain an unsupported deployment while enabled.
    steam_inventory_max_workers: int = Field(1, ge=1, le=64)
    # Per-account cap on listed items. When Steam reports more, retrieval
    # stops at the cap and the response is marked truncated (partialReason
    # "item_limit"), so memory per account is bounded by design.
    steam_inventory_max_items: int = Field(5000, ge=1, le=50000)
    # Process-wide cache budgets. When either is exceeded the least recently
    # used accounts are evicted first. The byte figure is the serialized
    # (UTF-8 JSON) size of an entry — a budgeting measure, not a claim
    # about Python process memory (RSS), which is larger per object.
    steam_inventory_cache_max_items: int = Field(100000, ge=100)
    steam_inventory_cache_max_bytes: int = Field(134217728, ge=1048576)
    # Upstream reader bounds: at most this many simultaneous accounts being
    # read, at most this many bytes per upstream page body, this many
    # upstream page requests per UTC day in total, and at least this many
    # seconds between two account fetches (provider-wide pacing on top of
    # the per-page delay).
    steam_inventory_max_upstream_concurrency: int = Field(2, ge=1, le=8)
    steam_inventory_max_page_bytes: int = Field(8388608, ge=65536)
    steam_inventory_daily_request_budget: int = Field(2000, ge=1)
    steam_inventory_min_fetch_interval: float = Field(2.0, ge=0.0)
    # Accumulated upstream payload ceiling across all pages of one fetch
    # (per-page cap above bounds each page; this bounds the sum retained),
    # and the maximum number of distinct account retrievals pending at once.
    steam_inventory_max_total_bytes: int = Field(33554432, ge=1048576)
    steam_inventory_max_pending_retrievals: int = Field(8, ge=1, le=128)
    # Seconds before a cached inventory counts as old, and between two manual
    # refreshes of one account. Page size is Steam's maximum unless lowered.
    steam_inventory_cache_ttl: int = Field(900, ge=60)
    steam_inventory_refresh_cooldown: int = Field(60, ge=10)
    steam_inventory_page_size: int = Field(2000, ge=250, le=2000)
    # Phase 03.1/03.1.1: Market pricing provider. FAIL CLOSED by default.
    # Both flags must be set by the deployment owner, AND the provider name
    # must be one this code actually implements, before any upstream request
    # is made. See docs/PHASE03_1_MARKET_PRICING.md and docs/PROVIDERS.md.
    market_pricing_provider_enabled: bool = False
    market_pricing_provider_authorized: bool = False
    market_pricing_provider: str = "skinport"
    market_pricing_default_currency: str = "EUR"
    # Currencies the API will resolve. Each extra currency multiplies upstream
    # traffic (one bulk snapshot per currency per dataset), so the allowlist
    # starts as EUR-only and is opt-in. Requests for anything else are
    # rejected explicitly instead of being silently coerced.
    market_pricing_currency_allowlist: str = "EUR"
    # Per-dataset freshness. Catalog (/v1/items) and sales history
    # (/v1/sales/history) refresh independently; neither interval may drop
    # below the documented 5-minute provider window.
    market_pricing_catalog_refresh_seconds: int = Field(330, ge=300)
    market_pricing_sales_refresh_seconds: int = Field(330, ge=300)
    # Documented Skinport quota: 8 requests / 5 minutes shared by /v1/items
    # and /v1/sales/history. The ceiling here cannot be raised above the
    # documented limit (le=8 / ge=300), and the limiter clamps again.
    market_pricing_max_requests_per_window: int = Field(8, ge=1, le=8)
    market_pricing_window_seconds: float = Field(300.0, ge=300.0, le=3600.0)
    # Last-known-good retention and memory bounds. Snapshots older than
    # market_pricing_cache_max_stale_seconds are never served as "stale".
    market_pricing_cache_max_stale_seconds: int = Field(3600, ge=300)
    market_pricing_cache_max_entries: int = Field(6, ge=1, le=24)
    market_pricing_max_refresh_concurrency: int = Field(2, ge=1, le=4)
    # Item ceiling per snapshot. Measured on this build: a catalog item costs
    # ~3 KiB retained and a sales aggregate ~5.7 KiB, so the default bounds a
    # full catalog plus a full sales snapshot to roughly 90 + 170 MB. Raising
    # it trades memory for headroom; the provider fails closed (and keeps the
    # last known snapshot) when a payload exceeds it.
    market_pricing_max_items: int = Field(30000, ge=1000, le=200000)
    market_pricing_max_key_length: int = Field(200, ge=32, le=512)
    market_pricing_max_batch_keys: int = Field(100, ge=1, le=200)
    market_pricing_max_batch_body_bytes: int = Field(16384, ge=1024, le=65536)
    market_pricing_api_rate_limit_per_minute: int = Field(120, ge=1, le=600)
    market_pricing_timeout_seconds: float = Field(20.0, ge=5.0, le=60.0)
    market_pricing_max_compressed_bytes: int = Field(16777216, ge=65536, le=67108864)
    market_pricing_max_decompressed_bytes: int = Field(67108864, ge=65536, le=268435456)
    cs2cap_api_key: str = ""
    cs2cap_artwork_authorized: bool = False
    cs2cap_private_preview: bool = False
    cs2cap_preview_steam_id: str = ""
    skinport_client_id: str = ""
    skinport_client_secret: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def market_pricing_configuration_problem(self) -> str | None:
        """Return why this configuration cannot be served, or ``None``.

        Phase 03.1.2 restricts the MVP to **one** enabled currency. Refresh
        pacing is claimed per ``(provider, dataset)`` under the single
        documented provider quota; with two currencies enabled, one currency's
        refresh consumed the pacing slot and users of the default currency got
        ``provider_pacing`` 503s. Currency-aware pacing under the shared quota
        is deferred, so more than one currency is refused rather than served
        badly. The ordering also means an extra currency can never silently
        multiply upstream traffic.
        """
        if self.market_pricing_provider.strip().lower() not in MARKET_PRICING_PROVIDERS:
            return "unknown_provider"
        if len(self.market_pricing_allowed_currencies()) != 1:
            return "multi_currency"
        if self.market_pricing_provider.strip().lower() == "cs2cap":
            if (
                not self.cs2cap_api_key.strip() or not self.cs2cap_private_preview
                or len(self.cs2cap_preview_steam_id) != 17
                or not self.cs2cap_preview_steam_id.isascii()
                or not self.cs2cap_preview_steam_id.isdecimal()
            ):
                return "cs2cap_preview_credentials"
        return None

    def market_pricing_provider_state(self) -> str:
        """Why the market pricing provider is or is not active. Fail closed.

        ``active`` requires both owner flags, a provider name this build
        actually implements, and a supported deployment shape (one enabled
        currency). Anything else is ``misconfigured`` and can never report
        itself as active.
        """
        if not self.market_pricing_provider_enabled:
            return "disabled"
        if not self.market_pricing_provider_authorized:
            return "unauthorized"
        if self.market_pricing_configuration_problem() is not None:
            return "misconfigured"
        return "active"

    def market_pricing_allowed_currencies(self) -> frozenset[str]:
        """Currencies clients may request, always including the default."""
        allowed = {
            part.strip().upper()
            for part in (self.market_pricing_currency_allowlist or "").split(",")
            if part.strip()
        }
        allowed = {code for code in allowed if code in MARKET_SUPPORTED_CURRENCIES}
        default = self.market_pricing_default_currency.strip().upper()
        if default not in MARKET_SUPPORTED_CURRENCIES:
            default = "EUR"
        allowed.add(default)
        return frozenset(allowed)

    def inventory_provider_state(self):
        """Why the inventory provider is or is not active. Fail closed.

        ``active`` only when explicitly enabled AND explicitly authorized by
        the deployment owner, with a deployment shape the protections can
        actually cover (one worker).
        """
        if not self.steam_inventory_provider_enabled:
            return "disabled"
        if not self.steam_inventory_provider_authorized:
            return "unauthorized"
        if self.steam_inventory_max_workers != 1:
            return "multi-worker"
        return "active"


settings = Settings()
