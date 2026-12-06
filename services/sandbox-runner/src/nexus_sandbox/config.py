"""Validated sandbox runner configuration from ``NEXUS_SANDBOX_*`` environment variables."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]
_INSTANCE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")
_DOCKER_HOST = re.compile(r"^(unix|tcp|http|https)://")


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


def _driver_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ConfigurationError("NEXUS_SANDBOX_DATABASE_URL must use the postgresql:// scheme.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_SANDBOX_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None
    control_plane_url: str = "http://control-plane:8000"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=10.0, ge=0, le=300)
    knowledge_url: str = "http://knowledge-engine:8000"

    # Docker Engine API, reached through a restricted socket proxy (never the raw socket in Compose).
    docker_host: str = "tcp://docker-proxy:2375"
    docker_timeout_seconds: int = Field(default=60, ge=5, le=600)
    # Labels every sandbox container with this name; the reaper only touches containers of its own instance.
    instance_name: str = "default"
    sandbox_image: str = "nexus/sandbox-python:local"

    # Per-sandbox resource limits.
    memory_limit_mb: int = Field(default=512, ge=64, le=8192)
    cpu_limit: float = Field(default=1.0, gt=0, le=8)
    pids_limit: int = Field(default=256, ge=16, le=4096)
    workspace_size_mb: int = Field(default=256, ge=16, le=4096)
    tmp_size_mb: int = Field(default=64, ge=8, le=1024)

    default_ttl_seconds: int = Field(default=1800, ge=60, le=86_400)
    max_ttl_seconds: int = Field(default=7200, ge=60, le=86_400)
    command_timeout_seconds: int = Field(default=300, ge=1, le=900)
    max_command_timeout_seconds: int = Field(default=900, ge=1, le=900)
    max_output_bytes: int = Field(default=65_536, ge=1024, le=4_194_304)
    max_archive_bytes: int = Field(default=100 * 1024 * 1024, ge=1024)
    max_snapshot_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    max_snapshot_files: int = Field(default=20_000, ge=1)
    max_file_bytes: int = Field(default=1_048_576, ge=1024, le=8_388_608)
    max_tree_entries: int = Field(default=5000, ge=10, le=100_000)
    reaper_interval_seconds: int = Field(default=60, ge=5)

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    max_request_bytes: int = Field(default=4 * 1_048_576, ge=1024)
    background_tasks_enabled: bool = True
    outbox_poll_seconds: float = Field(default=2.0, gt=0)

    @model_validator(mode="after")
    def _validate(self) -> Self:
        problems: list[str] = []
        if not _INSTANCE.match(self.instance_name):
            problems.append(
                "NEXUS_SANDBOX_INSTANCE_NAME must be lowercase letters, digits, hyphens"
            )
        if not _DOCKER_HOST.match(self.docker_host):
            problems.append("NEXUS_SANDBOX_DOCKER_HOST must be a unix://, tcp://, or https:// URL")
        if self.default_ttl_seconds > self.max_ttl_seconds:
            problems.append(
                "NEXUS_SANDBOX_DEFAULT_TTL_SECONDS exceeds NEXUS_SANDBOX_MAX_TTL_SECONDS"
            )
        if self.command_timeout_seconds > self.max_command_timeout_seconds:
            problems.append(
                "NEXUS_SANDBOX_COMMAND_TIMEOUT_SECONDS exceeds NEXUS_SANDBOX_MAX_COMMAND_TIMEOUT_SECONDS"
            )
        if self.environment != "test":
            problems.extend(
                f"{name} is required"
                for name, value in (
                    ("NEXUS_SANDBOX_DATABASE_URL", self.database_url),
                    ("NEXUS_SANDBOX_SERVICE_TOKEN", self.service_token),
                )
                if value is None
            )
        if self.environment == "production" and self.docker_host.startswith("unix://"):
            problems.append(
                "NEXUS_SANDBOX_DOCKER_HOST must point to the restricted socket proxy in production"
            )
        if problems:
            raise ConfigurationError(
                "Invalid sandbox runner configuration: " + "; ".join(problems) + "."
            )
        return self

    @property
    def async_database_url(self) -> str:
        if self.database_url is None:
            return "postgresql+psycopg://unconfigured@127.0.0.1:1/nexus_sandbox"
        return _driver_url(self.database_url.get_secret_value())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
