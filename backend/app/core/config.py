from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    # Phase 03.1: Market pricing provider. FAIL CLOSED by default.
    market_pricing_provider_enabled: bool = False
    market_pricing_provider_authorized: bool = False
    market_pricing_provider: str = "skinport"
    market_pricing_default_currency: str = "EUR"
    market_pricing_refresh_interval_seconds: int = Field(330, ge=330)
    market_pricing_max_requests_per_window: int = Field(8, ge=1, le=60)
    market_pricing_window_seconds: float = Field(300.0, ge=60.0)
    market_pricing_timeout_seconds: float = Field(20.0, ge=5.0, le=60.0)
    market_pricing_max_compressed_bytes: int = Field(16777216, ge=65536)
    market_pricing_max_decompressed_bytes: int = Field(67108864, ge=65536)
    skinport_client_id: str = ""
    skinport_client_secret: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def market_pricing_provider_state(self):
        """Why the market pricing provider is or is not active. Fail closed."""
        if not self.market_pricing_provider_enabled:
            return "disabled"
        if not self.market_pricing_provider_authorized:
            return "unauthorized"
        return "active"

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
