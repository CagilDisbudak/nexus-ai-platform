"""Validated workflow worker configuration from ``NEXUS_WORKFLOWS_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


def _driver_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ConfigurationError("NEXUS_WORKFLOWS_DATABASE_URL must use the postgresql:// scheme.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_WORKFLOWS_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)

    # The worker authenticates to the control plane's internal API with this token (service `workflow-worker`).
    control_plane_url: str = "http://control-plane:8000"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=10.0, ge=0, le=300)
    # Flowable REST API of the workflow bridge (service token `workflow-worker`).
    bridge_url: str = "http://workflow-bridge:8080"
    bridge_token: SecretStr | None = None

    llm_gateway_url: str = "http://llm-gateway:8000"
    agents_url: str = "http://agent-engine:8000"
    knowledge_url: str = "http://knowledge-engine:8000"
    hub_url: str = "http://mcp-hub:8000"
    sandbox_url: str = "http://sandbox-runner:8000"

    max_request_bytes: int = Field(default=1_048_576, ge=1024, le=16_777_216)
    outbox_poll_seconds: float = Field(default=2.0, gt=0, le=60)

    worker_id: str = "workflow-worker"
    worker_enabled: bool = True
    poll_seconds: float = Field(default=1.0, gt=0, le=60)
    jobs_per_poll: int = Field(default=5, ge=1, le=50)
    concurrency: int = Field(default=4, ge=1, le=32)
    # Waiting for a hub approval re-offers the job after this many seconds (no retry is spent).
    approval_poll_seconds: int = Field(default=15, ge=1, le=3600)
    approval_sweep_seconds: float = Field(default=5.0, gt=0, le=600)
    # Agent and evaluation nodes poll their execution at this interval.
    task_poll_seconds: float = Field(default=2.0, gt=0, le=60)
    http_request_max_bytes: int = Field(default=1_048_576, ge=1024, le=16_777_216)

    # Kafka (enterprise profile, ADR-0037): approval decisions arrive as events; without Kafka the approval sweep
    # polls the control plane.
    kafka_bootstrap: str | None = None
    kafka_group: str = "nexus-workflow-worker"
    kafka_max_attempts: int = Field(default=5, ge=1, le=50)

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.environment == "test":
            return self
        problems: list[str] = []
        for name, value in (
            ("NEXUS_WORKFLOWS_DATABASE_URL", self.database_url),
            ("NEXUS_WORKFLOWS_SERVICE_TOKEN", self.service_token),
            ("NEXUS_WORKFLOWS_BRIDGE_TOKEN", self.bridge_token),
        ):
            if value is None:
                problems.append(f"{name} is required")
        if problems:
            raise ConfigurationError(
                "Invalid workflow worker configuration: " + "; ".join(problems) + "."
            )
        return self

    @property
    def async_database_url(self) -> str:
        if self.database_url is None:
            raise ConfigurationError("NEXUS_WORKFLOWS_DATABASE_URL is required.")
        return _driver_url(self.database_url.get_secret_value())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
