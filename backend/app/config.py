"""Configuration errors fail closed. Local mode can start without billable services."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )
    environment: Literal["local", "production"] = "local"
    auth_mode: Literal["guest", "clerk", "both"] | None = None
    clerk_issuer: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: SecretStr | None = None
    llm_provider: Literal["openai", "compatible"] = "openai"
    llm_base_url: str | None = None
    llm_model: str = "gpt-4.1-mini"
    llm_api_key: SecretStr | None = None
    adzuna_app_id: SecretStr | None = None
    adzuna_app_key: SecretStr | None = None
    guest_daily: int = Field(3, ge=1)
    user_daily: int = Field(15, ge=1)
    global_daily: int = Field(50, ge=1)
    starts_per_minute: int = Field(5, ge=1)
    expiry_days: int = Field(14, ge=1)

    @property
    def configured(self) -> bool:
        return bool(self.llm_api_key and self.adzuna_app_id and self.adzuna_app_key)

    @model_validator(mode="after")
    def guard(self):
        if self.environment == "production":
            if not (self.database_url and self.auth_mode and self.configured):
                raise ValueError("Set database, explicit auth mode and both providers")
            if not self.cors_origins or any(
                not x.startswith("https://") for x in self.cors_origins
            ):
                raise ValueError("Production requires HTTPS origins")
        if self.auth_mode in ("clerk", "both"):
            issuer = urlsplit(self.clerk_issuer)
            if issuer.scheme != "https" or not issuer.hostname or issuer.path:
                raise ValueError("Set Clerk issuer to its exact HTTPS origin")
        if self.llm_provider == "compatible" and not (self.llm_base_url or "").startswith(
            "https://"
        ):
            raise ValueError("Compatible provider needs a trusted HTTPS base URL")
        return self
