"""Configuration errors fail closed. Local mode can start without billable services."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
TOKEN_HARBOR_URL = "https://tokenharbor.ai/v1"
TOKEN_HARBOR_MODEL = "deepseek-v4.1-flash:free"


def _https_origin(value: str) -> bool:
    """Require exact HTTPS origin with no path, query, fragment, or trailing slash."""
    parts = urlsplit(value)
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and not (parts.path or parts.query or parts.fragment)
    )


class Settings(BaseSettings):
    # Resolve from this module, not the caller's working directory. A local .env
    # symlink lets the API, live tests and sample CLI share one private file.
    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV, extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )
    environment: Literal["local", "production"] = "local"
    auth_mode: Literal["guest", "clerk", "both"] | None = None
    clerk_issuer: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: SecretStr | None = None
    # Default factories read previously validated fields, so the gateway secret
    # must be declared before provider selection, and provider before model.
    tokenharbour_api: SecretStr | None = Field(None, exclude=True)
    llm_provider: Literal["tokenharbor", "openai", "compatible"] = Field(
        default_factory=lambda data: "tokenharbor" if data["tokenharbour_api"] else "openai"
    )
    llm_base_url: str | None = None
    llm_model: str = Field(
        default_factory=lambda data: (
            TOKEN_HARBOR_MODEL if data["llm_provider"] == "tokenharbor" else "gpt-4.1-mini"
        )
    )
    llm_api_key: SecretStr | None = None
    jobs_provider: Literal["public", "greenhouse", "adzuna"] = "greenhouse"
    adzuna_app_id: SecretStr | None = None
    adzuna_app_key: SecretStr | None = None
    guest_daily: int = Field(3, ge=1)
    user_daily: int = Field(15, ge=1)
    global_daily: int = Field(50, ge=1)
    starts_per_minute: int = Field(5, ge=1)
    expiry_days: int = Field(14, ge=1)

    @property
    def model_key(self) -> SecretStr | None:
        """Keep provider keys separate: never send a gateway key to a custom host."""
        return self.tokenharbour_api if self.llm_provider == "tokenharbor" else self.llm_api_key

    @property
    def model_endpoint(self) -> str:
        if self.llm_provider == "tokenharbor":
            return TOKEN_HARBOR_URL
        if self.llm_provider == "compatible":
            return self.llm_base_url
        return "https://api.openai.com/v1"

    @property
    def missing_credentials(self) -> list[str]:
        fields = {
            "TOKENHARBOUR_API"
            if self.llm_provider == "tokenharbor"
            else "LLM_API_KEY": self.model_key,
        }
        if self.jobs_provider == "adzuna":
            fields.update(ADZUNA_APP_ID=self.adzuna_app_id, ADZUNA_APP_KEY=self.adzuna_app_key)
        return [name for name, value in fields.items() if not value]

    @property
    def configured(self) -> bool:
        return not self.missing_credentials

    @model_validator(mode="after")
    def guard(self):
        if self.environment == "production":
            if not (self.database_url and self.auth_mode and self.configured):
                raise ValueError(
                    "Set database, explicit auth mode and required provider credentials"
                )
            if not self.cors_origins or any(not _https_origin(x) for x in self.cors_origins):
                raise ValueError("Production requires exact HTTPS origins without trailing slashes")
        if self.auth_mode in ("clerk", "both"):
            if not _https_origin(self.clerk_issuer):
                raise ValueError("Set Clerk issuer to its exact HTTPS origin")
        if self.llm_provider == "compatible":
            base = urlsplit(self.llm_base_url or "")
            if base.scheme != "https" or not base.hostname:
                raise ValueError("Compatible provider needs a trusted HTTPS base URL")
        return self
