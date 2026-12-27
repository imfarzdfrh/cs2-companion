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
    # Deployment shape. The cache and the 429 cooldown are process-local, so
    # scaling workers multiplies upstream traffic while every worker keeps a
    # private cooldown. The provider only activates with one declared worker
    # unless steam_inventory_require_single_worker is turned off explicitly.
    steam_inventory_max_workers: int = Field(1, ge=1, le=64)
    steam_inventory_require_single_worker: bool = True
    # Per-account cap on listed items. When Steam reports more, retrieval
    # stops at the cap and the response is marked truncated (partialReason
    # "item_limit"), so memory per account is bounded by design.
    steam_inventory_max_items: int = Field(5000, ge=1, le=50000)
    # Process-wide cache budgets. When either is exceeded the least recently
    # used accounts are evicted first. The byte estimate is the serialized
    # size of an entry, computed once when it is stored.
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
    # Seconds before a cached inventory counts as old, and between two manual
    # refreshes of one account. Page size is Steam's maximum unless lowered.
    steam_inventory_cache_ttl: int = Field(900, ge=60)
    steam_inventory_refresh_cooldown: int = Field(60, ge=10)
    steam_inventory_page_size: int = Field(2000, ge=250, le=2000)
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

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
        if self.steam_inventory_require_single_worker and self.steam_inventory_max_workers != 1:
            return "multi-worker"
        return "active"


settings = Settings()
