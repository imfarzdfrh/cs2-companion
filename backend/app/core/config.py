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
    # Seconds before a cached inventory counts as old, and between two manual
    # refreshes of one account. Page size is Steam's maximum unless lowered.
    steam_inventory_cache_ttl: int = Field(900, ge=60)
    steam_inventory_refresh_cooldown: int = Field(60, ge=10)
    steam_inventory_page_size: int = Field(2000, ge=250, le=2000)
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
