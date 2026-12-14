from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PLACEHOLDER_MARKERS = ("your-tenant", "your-auth0", "placeholder")


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SignAdapt API"
    app_version: str = "0.3.0"
    app_env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000

    cors_origins: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    max_text_length: int = 2000

    auth0_domain: str = ""
    auth0_audience: str = ""
    auth0_issuer: str = ""
    auth0_algorithms: List[str] = ["RS256"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("auth0_algorithms", mode="before")
    @classmethod
    def parse_algorithms(cls, value):
        if isinstance(value, str):
            algos = [item.strip().upper() for item in value.split(",") if item.strip()]
        else:
            algos = [str(item).strip().upper() for item in value if str(item).strip()]
        return [alg for alg in algos if alg != "NONE"] or ["RS256"]

    @property
    def is_auth0_configured(self) -> bool:
        domain = self.auth0_domain.strip().lower()
        audience = self.auth0_audience.strip().lower()
        if not domain or not audience:
            return False
        if any(marker in domain for marker in PLACEHOLDER_MARKERS):
            return False
        if any(marker in audience for marker in PLACEHOLDER_MARKERS):
            return False
        return True

    @property
    def resolved_auth0_issuer(self) -> str:
        if self.auth0_issuer.strip():
            issuer = self.auth0_issuer.strip()
            return issuer if issuer.endswith("/") else f"{issuer}/"
        domain = self.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        return f"https://{domain}/"

    @property
    def jwks_url(self) -> str:
        domain = self.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
        return f"https://{domain}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
