"""Validated MCP hub configuration from ``NEXUS_HUB_*`` environment variables."""

from __future__ import annotations

import base64
import binascii
import json
import secrets
from functools import lru_cache
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "production"]


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


class StdioServer(BaseModel):
    """An operator-approved command the hub may launch over stdio. Tenants can only choose among these."""

    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    description: str = ""


def decode_key(value: str) -> bytes:
    candidate = value.strip()
    try:
        raw = (
            bytes.fromhex(candidate)
            if len(candidate) == 64
            else base64.urlsafe_b64decode(candidate)
        )
    except (ValueError, binascii.Error) as exc:
        raise ConfigurationError(
            "NEXUS_HUB_ENCRYPTION_KEY must be 32 bytes (hex or base64)."
        ) from exc
    if len(raw) != 32:
        raise ConfigurationError("NEXUS_HUB_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    return raw


def _driver_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ConfigurationError("NEXUS_HUB_DATABASE_URL must use the postgresql:// scheme.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_HUB_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None
    encryption_key: SecretStr | None = None
    control_plane_url: str = "http://control-plane:8000"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=10.0, ge=0, le=300)

    # Outbound safety for HTTP MCP servers (same rules as the LLM gateway's provider URLs).
    allow_private_networks: bool = True
    allow_loopback: bool = False
    # Operator allowlist of stdio servers, JSON: {"key": {"command": "...", "args": [...], "description": "..."}}.
    stdio_servers: Annotated[dict[str, StdioServer], NoDecode] = Field(default_factory=dict)

    default_timeout_seconds: int = Field(default=30, ge=1, le=120)
    max_timeout_seconds: int = Field(default=120, ge=1, le=600)
    default_max_output_bytes: int = Field(default=16_384, ge=1024, le=1_048_576)
    approval_ttl_seconds: int = Field(default=86_400, ge=60, le=604_800)
    health_interval_seconds: int = Field(default=300, ge=30)

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)
    background_tasks_enabled: bool = True
    outbox_poll_seconds: float = Field(default=2.0, gt=0)

    @field_validator("stdio_servers", mode="before")
    @classmethod
    def _parse_stdio(cls, value: Any) -> Any:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value

    @model_validator(mode="after")
    def _validate(self) -> Self:
        if self.encryption_key is not None:
            decode_key(self.encryption_key.get_secret_value())
        for key in self.stdio_servers:
            if not key.replace("-", "").isalnum() or key != key.lower():
                raise ConfigurationError(
                    f"Invalid stdio server key {key!r} (lowercase letters, digits, hyphens)."
                )
        if self.environment == "test":
            return self
        problems = [
            f"{name} is required"
            for name, value in (
                ("NEXUS_HUB_DATABASE_URL", self.database_url),
                ("NEXUS_HUB_ENCRYPTION_KEY", self.encryption_key),
                ("NEXUS_HUB_SERVICE_TOKEN", self.service_token),
            )
            if value is None
        ]
        if self.environment == "production" and self.allow_loopback:
            problems.append("NEXUS_HUB_ALLOW_LOOPBACK must be false in production")
        if problems:
            raise ConfigurationError("Invalid MCP hub configuration: " + "; ".join(problems) + ".")
        return self

    @property
    def async_database_url(self) -> str:
        if self.database_url is None:
            return "postgresql+psycopg://unconfigured@127.0.0.1:1/nexus_integrations"
        return _driver_url(self.database_url.get_secret_value())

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
