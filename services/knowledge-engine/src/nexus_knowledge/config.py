"""Validated knowledge engine configuration from ``NEXUS_KNOWLEDGE_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]

# all-MiniLM-L6-v2 separates relevant from unrelated passages clearly (measured 2026-12-06: relevant 0.69 to 0.78,
# unrelated below 0.18 cosine), so a fixed threshold can decide "insufficient evidence" (ADR-0020).
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


def _driver_url(url: str, driver: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return f"postgresql+{driver}://" + url[len(prefix) :]
    raise ConfigurationError("NEXUS_KNOWLEDGE_DATABASE_URL must use the postgresql:// scheme.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_KNOWLEDGE_", extra="ignore", frozen=True)

    environment: Environment = "development"
    database_url: SecretStr | None = None

    control_plane_url: str = "http://control-plane:8000"
    service_token: SecretStr | None = None
    authz_cache_ttl_seconds: float = Field(default=30.0, ge=0, le=300)
    llm_gateway_url: str = "http://llm-gateway:8000"

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"
    trusted_proxy_count: int = Field(default=0, ge=0, le=5)

    # Uploads: the request limit leaves room for multipart framing around the file itself.
    max_upload_bytes: int = Field(default=20 * 1_048_576, ge=1024)
    max_extracted_characters: int = Field(default=5_000_000, ge=10_000)
    max_pdf_pages: int = Field(default=2_000, ge=1)

    broker_url: SecretStr | None = None
    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: SecretStr | None = None

    object_store: Literal["s3", "filesystem"] = "s3"
    s3_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_bucket: str = "nexus-knowledge"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    filesystem_root: str = (
        ".nexus/knowledge-objects"  # development and test backend only (gitignored)
    )

    # "deterministic" is a labeled, non-semantic test embedder; it is never the default outside tests.
    embedding_backend: Literal["fastembed", "deterministic"] = "fastembed"
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_cache_dir: str | None = None
    embedding_threads: int | None = Field(default=None, ge=1, le=64)

    stale_ingestion_seconds: int = Field(default=900, ge=60)
    outbox_poll_seconds: float = Field(default=2.0, gt=0)
    background_tasks_enabled: bool = True

    # Code intelligence (ADR-0031). Bundled sample repositories are read from this directory; the image
    # copies the repository's `examples/` directory there. For local runs, point it at `examples/`.
    code_examples_dir: str = "/opt/nexus/examples"
    code_max_archive_bytes: int = Field(default=50 * 1_048_576, ge=1024)
    code_max_files: int = Field(default=20_000, ge=10)
    # Files larger than this are left out of snapshots (and therefore out of the analysis).
    code_max_file_bytes: int = Field(default=1_048_576, ge=1024)
    # Total size of the files kept in one snapshot, and of everything an archive may expand to.
    code_max_snapshot_bytes: int = Field(default=100 * 1_048_576, ge=1024)
    code_max_extracted_bytes: int = Field(default=500 * 1_048_576, ge=1024)
    code_git_binary: str = "git"
    code_git_timeout_seconds: float = Field(default=180.0, gt=0, le=3600)
    code_git_max_bytes: int = Field(default=300 * 1_048_576, ge=1024)
    # Git hosts: link-local, metadata, multicast, reserved, and unspecified addresses are always refused.
    code_git_allow_private_networks: bool = False
    code_git_allow_loopback: bool = False
    code_max_search_chunks: int = Field(default=10_000, ge=1)

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.environment == "test":
            return self
        problems: list[str] = []
        if self.database_url is None:
            problems.append("NEXUS_KNOWLEDGE_DATABASE_URL is required")
        if self.service_token is None:
            problems.append("NEXUS_KNOWLEDGE_SERVICE_TOKEN is required")
        if self.broker_url is None:
            problems.append("NEXUS_KNOWLEDGE_BROKER_URL is required")
        if self.object_store == "s3" and (self.s3_access_key is None or self.s3_secret_key is None):
            problems.append(
                "NEXUS_KNOWLEDGE_S3_ACCESS_KEY and NEXUS_KNOWLEDGE_S3_SECRET_KEY are required"
            )
        if self.environment == "production":
            if self.object_store == "filesystem":
                problems.append("the filesystem object store is for development only")
            if self.embedding_backend == "deterministic":
                problems.append("the deterministic embedder is for tests only")
        if problems:
            raise ConfigurationError(
                "Invalid knowledge engine configuration: " + "; ".join(problems) + "."
            )
        return self

    def _raw_database_url(self) -> str:
        if self.database_url is None:
            return "postgresql://unconfigured@127.0.0.1:1/nexus_knowledge"
        return self.database_url.get_secret_value()

    @property
    def async_database_url(self) -> str:
        return _driver_url(self._raw_database_url(), "psycopg")

    @property
    def sync_database_url(self) -> str:
        # psycopg 3 serves both the async API engine and the synchronous worker engine.
        return _driver_url(self._raw_database_url(), "psycopg")

    @property
    def max_request_bytes(self) -> int:
        # Repository archives may be larger than documents; each endpoint enforces its own limit.
        return max(self.max_upload_bytes, self.code_max_archive_bytes) + 64 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
