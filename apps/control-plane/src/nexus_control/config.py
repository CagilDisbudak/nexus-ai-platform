"""Typed, validated configuration for the control plane.

All runtime configuration comes from environment variables prefixed with ``NEXUS_``. Validation runs once
at import time so that misconfiguration fails fast with a clear message instead of surfacing later as a
security weakness (for example a default secret key in production).
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "production"]
RegistrationMode = Literal["open", "invite_only", "disabled"]

CommaSeparated = Annotated[list[str], NoDecode]

_INSECURE_SECRET_MARKERS = ("change-me", "changeme", "insecure", "example")
_MIN_PRODUCTION_SECRET_LENGTH = 50
_MIN_SERVICE_TOKEN_LENGTH = 32


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


class DatabaseConfig:
    """Connection parameters parsed from a ``postgresql://`` URL."""

    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in {"postgres", "postgresql"}:
            raise ConfigurationError("NEXUS_DATABASE_URL must use the postgresql:// scheme.")
        if not parts.path or parts.path == "/":
            raise ConfigurationError("NEXUS_DATABASE_URL must include a database name.")
        self.name = unquote(parts.path.lstrip("/"))
        self.user = unquote(parts.username or "")
        self.password = unquote(parts.password or "")
        self.host = parts.hostname or "localhost"
        self.port = parts.port or 5432


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_", extra="ignore", frozen=True)

    environment: Environment = "development"
    secret_key: SecretStr | None = None
    debug: bool = False
    allowed_hosts: CommaSeparated = Field(default_factory=lambda: ["localhost", "127.0.0.1"])

    database_url: SecretStr | None = None
    database_conn_max_age: int = Field(default=60, ge=0)
    redis_url: SecretStr | None = None

    # Logging
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    # HTTP and browser security
    allowed_origins: CommaSeparated = Field(default_factory=list)
    cors_allowed_origins: CommaSeparated = Field(default_factory=list)
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)
    cookie_secure: bool | None = None
    secure_ssl_redirect: bool = False
    api_docs_enabled: bool = True

    # Authentication
    registration_mode: RegistrationMode = "open"
    jwt_issuer: str = "nexus-control-plane"
    jwt_audience: str = "nexus-api"
    jwt_private_key_file: Path | None = None
    jwt_previous_public_key_files: CommaSeparated = Field(default_factory=list)
    jwt_auto_generate_keys: bool | None = None
    jwt_key_dir: Path = Path(".nexus/keys")
    access_token_ttl_seconds: int = Field(default=600, ge=60, le=3600)
    refresh_token_ttl_seconds: int = Field(default=7 * 24 * 3600, ge=3600)
    session_max_age_seconds: int = Field(default=30 * 24 * 3600, ge=3600)
    refresh_reuse_leeway_seconds: int = Field(default=10, ge=0, le=60)

    # API keys and audit
    api_key_default_ttl_days: int = Field(default=90, ge=1)
    api_key_max_ttl_days: int = Field(default=365, ge=1)
    audit_retention_days: int = Field(default=400, ge=30)

    # Rate limits (DRF throttle syntax: "<count>/<second|minute|hour|day>")
    throttle_login_ip: str = "10/minute"
    throttle_login_email: str = "5/minute"
    throttle_register: str = "5/hour"
    throttle_refresh: str = "30/minute"
    throttle_user: str = "600/minute"
    throttle_anon: str = "60/minute"

    static_root: Path = Path("staticfiles")

    # Service-to-service authentication for /internal/v1 (comma-separated "name:token" pairs).
    internal_service_tokens: Annotated[dict[str, SecretStr], NoDecode] = Field(default_factory=dict)
    # Services allowed to exchange a caller's credential for a delegation token (comma-separated names).
    # The knowledge engine runs RAG evaluations with a delegation (ADR-0035).
    delegation_services: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["agent-engine", "knowledge-engine"]
    )
    delegation_max_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    # Services allowed to create and consume approval requests on behalf of a caller (ADR-0027).
    # The agent engine requests approvals for SDLC stages (plan, final change) in Phase 6.
    # The workflow worker requests Human Approval nodes' decisions (ADR-0036).
    approval_services: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["mcp-hub", "agent-engine", "workflow-worker"]
    )
    # Services allowed to read approval requests and cancel pending ones.
    approval_readers: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["mcp-hub", "agent-engine", "workflow-worker"]
    )
    # Workflow bridge (Spring Boot + Flowable, enterprise profile; ADR-0036). Unset: publishing and running
    # workflows answer 503 workflows_unavailable; drafts and validation still work.
    workflow_bridge_url: str | None = None
    workflow_bridge_token: SecretStr | None = None
    # Kafka bootstrap servers (enterprise profile, ADR-0037). Set: domain events (approval decisions) are written to
    # the transactional outbox and relayed by `relay_domain_events`. Unset: no domain events are written.
    kafka_bootstrap: str | None = None
    # Lifetime of the short delegations the workflow worker obtains per job.
    workflow_delegation_ttl_seconds: int = Field(default=900, ge=60, le=3600)

    @field_validator(
        "allowed_hosts",
        "allowed_origins",
        "cors_allowed_origins",
        "jwt_previous_public_key_files",
        "delegation_services",
        "approval_services",
        "approval_readers",
        mode="before",
    )
    @classmethod
    def _split_comma_separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("internal_service_tokens", mode="before")
    @classmethod
    def _parse_service_tokens(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        tokens: dict[str, str] = {}
        for item in (part.strip() for part in value.split(",")):
            if not item:
                continue
            name, separator, token = item.partition(":")
            if not separator or not name.strip() or len(token.strip()) < _MIN_SERVICE_TOKEN_LENGTH:
                raise ValueError(
                    "NEXUS_INTERNAL_SERVICE_TOKENS entries must look like name:token, with tokens of at "
                    f"least {_MIN_SERVICE_TOKEN_LENGTH} characters."
                )
            tokens[name.strip()] = token.strip()
        return tokens

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.api_key_default_ttl_days > self.api_key_max_ttl_days:
            raise ConfigurationError(
                "NEXUS_API_KEY_DEFAULT_TTL_DAYS exceeds NEXUS_API_KEY_MAX_TTL_DAYS."
            )
        if self.refresh_token_ttl_seconds > self.session_max_age_seconds:
            raise ConfigurationError("Refresh token lifetime cannot exceed the session lifetime.")
        if self.environment == "production":
            self._validate_production()
        elif self.environment == "development":
            if self.secret_key is None:
                raise ConfigurationError(
                    "NEXUS_SECRET_KEY is not set. Run `make env` to generate a local .env file."
                )
            if self.database_url is None:
                raise ConfigurationError("NEXUS_DATABASE_URL is not set.")
        return self

    def _validate_production(self) -> None:
        problems: list[str] = []
        secret = self.secret_key.get_secret_value() if self.secret_key else ""
        if len(secret) < _MIN_PRODUCTION_SECRET_LENGTH or any(
            marker in secret.lower() for marker in _INSECURE_SECRET_MARKERS
        ):
            problems.append(
                f"NEXUS_SECRET_KEY must be a random value of at least {_MIN_PRODUCTION_SECRET_LENGTH} characters"
            )
        if self.debug:
            problems.append("NEXUS_DEBUG must be false")
        if self.database_url is None:
            problems.append("NEXUS_DATABASE_URL is required")
        if self.redis_url is None:
            problems.append("NEXUS_REDIS_URL is required (shared rate-limit counters)")
        if "*" in self.allowed_hosts:
            problems.append("NEXUS_ALLOWED_HOSTS must list explicit host names")
        if self.jwt_private_key_file is None:
            problems.append("NEXUS_JWT_PRIVATE_KEY_FILE is required")
        if self.jwt_auto_generate_keys:
            problems.append("NEXUS_JWT_AUTO_GENERATE_KEYS must be false")
        if self.cookie_secure is False:
            problems.append("NEXUS_COOKIE_SECURE cannot be false")
        for name, token in self.internal_service_tokens.items():
            if any(
                marker in token.get_secret_value().lower() for marker in _INSECURE_SECRET_MARKERS
            ):
                problems.append(f"the internal service token for {name} is a placeholder")
        if problems:
            raise ConfigurationError(
                "Invalid production configuration: " + "; ".join(problems) + "."
            )

    # ------------------------------------------------------------------
    # Derived values
    # ------------------------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def effective_secret_key(self) -> str:
        if self.secret_key is not None:
            return self.secret_key.get_secret_value()
        # Only reachable in the test environment: an ephemeral key per process.
        return _ephemeral_secret()

    @property
    def effective_cookie_secure(self) -> bool:
        if self.cookie_secure is None:
            return self.is_production
        return self.cookie_secure

    @property
    def effective_jwt_auto_generate(self) -> bool:
        if self.jwt_auto_generate_keys is None:
            return not self.is_production
        return self.jwt_auto_generate_keys

    @property
    def database(self) -> DatabaseConfig:
        if self.database_url is None:
            # Test runs inject the URL (Testcontainers or CI); type checking only needs a syntactic value.
            return DatabaseConfig("postgresql://unconfigured@127.0.0.1:1/nexus_control")
        return DatabaseConfig(self.database_url.get_secret_value())


@lru_cache(maxsize=1)
def _ephemeral_secret() -> str:
    return secrets.token_urlsafe(64)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
