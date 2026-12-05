"""Validated gateway configuration from ``NEXUS_GATEWAY_*`` environment variables."""

from __future__ import annotations

import base64
import binascii
import secrets
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


def decode_key(value: str) -> bytes:
    """Accept a 32-byte key as 64 hex characters or URL-safe base64."""
    candidate = value.strip()
    try:
        raw = (
            bytes.fromhex(candidate)
            if len(candidate) == 64
            else base64.urlsafe_b64decode(candidate)
        )
    except (ValueError, binascii.Error) as exc:
        raise ConfigurationError(
            "NEXUS_GATEWAY_ENCRYPTION_KEY must be 32 bytes (hex or base64)."
        ) from exc
    if len(raw) != 32:
        raise ConfigurationError("NEXUS_GATEWAY_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    return raw


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_GATEWAY_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None
    encryption_key: SecretStr | None = None

    control_plane_url: str = "http://control-plane:8000"
    service_name: str = "llm-gateway"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=30.0, ge=0, le=300)

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    max_request_bytes: int = Field(default=4 * 1_048_576, ge=1024)

    # Outbound safety for provider endpoints (SSRF protection).
    allow_private_network_providers: bool = True
    allow_loopback_providers: bool = False

    # Resilience defaults (per-provider settings may override some of them).
    retry_base_delay_seconds: float = Field(default=0.5, ge=0)
    retry_max_delay_seconds: float = Field(default=8.0, ge=0)
    circuit_failure_threshold: int = Field(default=3, ge=1)
    circuit_reset_seconds: float = Field(default=30.0, ge=1)

    reservation_ttl_seconds: int = Field(default=900, ge=60)
    outbox_poll_seconds: float = Field(default=2.0, gt=0)
    background_tasks_enabled: bool = True

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.encryption_key is not None:
            decode_key(self.encryption_key.get_secret_value())
        if self.environment == "test":
            return self
        problems: list[str] = []
        if self.database_url is None:
            problems.append("NEXUS_GATEWAY_DATABASE_URL is required")
        if self.encryption_key is None:
            problems.append("NEXUS_GATEWAY_ENCRYPTION_KEY is required (run `make env`)")
        if self.service_token is None:
            problems.append("NEXUS_GATEWAY_SERVICE_TOKEN is required")
        if self.environment == "production" and self.allow_loopback_providers:
            problems.append("NEXUS_GATEWAY_ALLOW_LOOPBACK_PROVIDERS must be false in production")
        if problems:
            raise ConfigurationError("Invalid gateway configuration: " + "; ".join(problems) + ".")
        return self

    @property
    def async_database_url(self) -> str:
        if self.database_url is None:
            return "postgresql+psycopg://unconfigured@127.0.0.1:1/nexus_gateway"
        url = self.database_url.get_secret_value()
        for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        raise ConfigurationError("NEXUS_GATEWAY_DATABASE_URL must use the postgresql:// scheme.")

    @property
    def encryption_key_bytes(self) -> bytes:
        if self.encryption_key is not None:
            return decode_key(self.encryption_key.get_secret_value())
        return _ephemeral_key()  # test environment only (validated above)


@lru_cache(maxsize=1)
def _ephemeral_key() -> bytes:
    return secrets.token_bytes(32)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
