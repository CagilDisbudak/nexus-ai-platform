"""Validated knowledge engine configuration from ``NEXUS_KNOWLEDGE_*`` environment variables."""

from __future__ import annotations

import base64
import binascii
import secrets
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]

# all-MiniLM-L6-v2 separates relevant from unrelated passages clearly (measured 2026-12-06: relevant 0.69 to 0.78,
# unrelated below 0.18 cosine), so a fixed threshold can decide "insufficient evidence" (ADR-0020).
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
# MS MARCO MiniLM-L-6 cross-encoder (Apache-2.0, about 80 MB), run through ONNX Runtime by fastembed.
DEFAULT_RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


class ConfigurationError(RuntimeError):
    """Raised when the configuration is invalid for the selected environment."""


def decode_key(value: str) -> bytes:
    """A 32-byte AES key given as 64 hex characters or base64."""
    candidate = value.strip()
    try:
        raw = (
            bytes.fromhex(candidate)
            if len(candidate) == 64
            else base64.urlsafe_b64decode(candidate)
        )
    except (ValueError, binascii.Error) as exc:
        raise ConfigurationError(
            "NEXUS_KNOWLEDGE_ENCRYPTION_KEY must be 32 bytes (hex or base64)."
        ) from exc
    if len(raw) != 32:
        raise ConfigurationError("NEXUS_KNOWLEDGE_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    return raw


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
    embedding_backend: Literal["fastembed", "deterministic", "bedrock"] = "fastembed"
    # Amazon Bedrock embeddings (optional, ADR-0043): set NEXUS_KNOWLEDGE_EMBEDDING_BACKEND=bedrock and
    # NEXUS_KNOWLEDGE_EMBEDDING_MODEL=amazon.titan-embed-text-v2:0. Credentials: AWS default chain (IAM role).
    bedrock_region: str = "us-east-1"
    bedrock_embedding_dimension: int = 1024
    # Document text is sent to AWS: workspaces classified above this level are refused.
    bedrock_max_classification: Literal["public", "internal", "confidential", "restricted"] = (
        "internal"
    )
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

    # Retrieval strategies (ADR-0033). The reranker is a local cross-encoder; "deterministic" is a labeled
    # word-overlap reranker for tests only.
    reranker_backend: Literal["fastembed", "deterministic"] = "fastembed"
    reranker_model: str = DEFAULT_RERANKER_MODEL
    max_rerank_candidates: int = Field(default=50, ge=1, le=200)

    # Lexical (Elasticsearch) and graph (Neo4j) indexes (ADR-0034): derived, rebuildable, enterprise profile.
    # Unset URLs disable the hybrid and GraphRAG strategies.
    lexical_url: str | None = None
    lexical_username: str = "elastic"
    lexical_password: SecretStr | None = None
    lexical_index: str = "nexus-chunks"
    graph_url: str | None = None
    graph_username: str = "neo4j"
    graph_password: SecretStr | None = None
    graph_database: str = "neo4j"

    # Evaluation runs (ADR-0035) keep a delegation token encrypted with this AES-256 key (64 hex characters
    # or base64). Required outside tests; tests use a random per-process key.
    encryption_key: SecretStr | None = None
    evaluation_max_items: int = Field(default=500, ge=1, le=5000)

    @model_validator(mode="after")
    def _validate_for_environment(self) -> Self:
        if self.encryption_key is not None:
            decode_key(self.encryption_key.get_secret_value())
        if self.environment == "test":
            return self
        problems: list[str] = []
        if self.database_url is None:
            problems.append("NEXUS_KNOWLEDGE_DATABASE_URL is required")
        if self.service_token is None:
            problems.append("NEXUS_KNOWLEDGE_SERVICE_TOKEN is required")
        if self.encryption_key is None:
            problems.append("NEXUS_KNOWLEDGE_ENCRYPTION_KEY is required")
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
            if self.reranker_backend == "deterministic":
                problems.append("the deterministic reranker is for tests only")
        if self.lexical_url and self.lexical_password is None:
            problems.append("NEXUS_KNOWLEDGE_LEXICAL_PASSWORD is required with a lexical index URL")
        if self.graph_url and self.graph_password is None:
            problems.append("NEXUS_KNOWLEDGE_GRAPH_PASSWORD is required with a graph index URL")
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
