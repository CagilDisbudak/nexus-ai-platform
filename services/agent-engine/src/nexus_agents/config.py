"""Validated agent engine configuration from ``NEXUS_AGENTS_*`` environment variables."""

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
    candidate = value.strip()
    try:
        raw = (
            bytes.fromhex(candidate)
            if len(candidate) == 64
            else base64.urlsafe_b64decode(candidate)
        )
    except (ValueError, binascii.Error) as exc:
        raise ConfigurationError(
            "NEXUS_AGENTS_ENCRYPTION_KEY must be 32 bytes (hex or base64)."
        ) from exc
    if len(raw) != 32:
        raise ConfigurationError("NEXUS_AGENTS_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    return raw


def _driver_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ConfigurationError("NEXUS_AGENTS_DATABASE_URL must use the postgresql:// scheme.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_AGENTS_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None
    encryption_key: SecretStr | None = None

    control_plane_url: str = "http://control-plane:8000"
    llm_gateway_url: str = "http://llm-gateway:8000"
    knowledge_url: str = "http://knowledge-engine:8000"
    hub_url: str = "http://mcp-hub:8000"
    sandbox_url: str = "http://sandbox-runner:8000"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=30.0, ge=0, le=300)
    broker_url: SecretStr | None = None

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)

    # Limits applied on top of each agent's own configuration.
    max_timeout_seconds: int = Field(default=3600, ge=60, le=86400)
    max_iterations: int = Field(default=50, ge=1, le=500)
    max_delegation_depth: int = Field(default=2, ge=0, le=5)
    # A running execution whose heartbeat is older than this is considered abandoned and resumed.
    stale_execution_seconds: int = Field(default=120, ge=30)
    # Approvals: how often waiting executions poll for decisions, and how long a delegation should stay valid
    # for an approval to arrive (capped by the control plane's maximum delegation lifetime).
    approval_poll_seconds: float = Field(default=5.0, gt=0, le=300)
    approval_wait_seconds: int = Field(default=3300, ge=0, le=86_400)
    delegation_max_ttl_seconds: int = Field(default=3600, ge=300, le=86_400)
    model_call_timeout_seconds: float = Field(default=300.0, gt=0)
    # Bundled example skills (the image copies the repository's skills/ directory here).
    skills_catalog_dir: str = "skills"
    outbox_poll_seconds: float = Field(default=2.0, gt=0)
    background_tasks_enabled: bool = True

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.encryption_key is not None:
            decode_key(self.encryption_key.get_secret_value())
        if self.environment == "test":
            return self
        problems: list[str] = []
        for name, value in (
            ("NEXUS_AGENTS_DATABASE_URL", self.database_url),
            ("NEXUS_AGENTS_ENCRYPTION_KEY", self.encryption_key),
            ("NEXUS_AGENTS_SERVICE_TOKEN", self.service_token),
            ("NEXUS_AGENTS_BROKER_URL", self.broker_url),
        ):
            if value is None:
                problems.append(f"{name} is required")
        if problems:
            raise ConfigurationError(
                "Invalid agent engine configuration: " + "; ".join(problems) + "."
            )
        return self

    @property
    def async_database_url(self) -> str:
        if self.database_url is None:
            return "postgresql+psycopg://unconfigured@127.0.0.1:1/nexus_agents"
        return _driver_url(self.database_url.get_secret_value())

    @property
    def checkpoint_database_url(self) -> str:
        """Plain libpq URL for the LangGraph checkpointer (psycopg pool)."""
        return self.async_database_url.replace("postgresql+psycopg://", "postgresql://", 1)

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
