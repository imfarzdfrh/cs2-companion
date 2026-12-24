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
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
