from functools import lru_cache
from urllib.parse import urlsplit
from typing import Literal
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./companion-v2.db"
    app_origin: str = "http://localhost:3000"
    faceit_api_key: str = ""
    steam_api_key: str = ""
    faceit_webhook_secret: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_deployment(self):
        self.app_origin = self.app_origin.rstrip("/")
        url = urlsplit(self.app_origin)
        if (url.scheme not in {"http", "https"} or not url.hostname
                or url.username or url.password or url.path or url.query or url.fragment):
            raise ValueError("APP_ORIGIN must be an HTTP(S) origin, without a path")
        if self.environment == "production":
            if url.scheme != "https" or not self.database_url.startswith("postgresql"):
                raise ValueError("Production requires HTTPS and PostgreSQL")
            if not self.faceit_api_key:
                raise ValueError("Production requires a configured FACEIT key")
            if self.faceit_webhook_secret and len(self.faceit_webhook_secret) < 32:
                raise ValueError("Webhook secret must contain at least 32 characters")
        return self

    @property
    def secure_cookies(self):
        return self.environment == "production" or self.app_origin.startswith("https://")


@lru_cache
def get_settings():
    return Settings()


settings = get_settings()
