from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / ".env", extra="ignore")

    database_url: str = ""
    direct_database_url: str = ""
    clerk_issuer: str = ""
    clerk_jwt_key: str = ""
    clerk_secret_key: str = ""
    clerk_webhook_signing_secret: str = ""
    clerk_audience: str = ""
    clerk_authorized_parties: str = ""
    app_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://127.0.0.1:3100"
    demo_session_secret: str = ""
    demo_cookie_secure: bool = True
    hai_api_key: str = ""
    hai_api_base_url: str = "https://agp.eu.hcompany.ai"
    hai_model: str = ""
    live_provider_origins: str = "https://www.amazon.com,https://www.amazon.co.uk"

    @property
    def origins(self) -> tuple[str, ...]:
        return tuple(item.strip().rstrip("/") for item in self.app_origins.split(",") if item.strip())

    @property
    def authorized_parties(self) -> tuple[str, ...]:
        if not self.clerk_authorized_parties:
            return self.origins
        return tuple(item.strip().rstrip("/") for item in self.clerk_authorized_parties.split(",") if item.strip())


@lru_cache
def settings() -> Settings:
    return Settings()
