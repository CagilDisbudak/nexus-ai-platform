"""Knowledge engine data model (`nexus_knowledge`): knowledge bases, documents, versions, chunks, outbox,
and the code intelligence tables (repositories, versions, files, symbols, edges, dependencies; ADR-0031).

Every row carries `organization_id` and `workspace_id` so queries are filtered by tenant without joins.
Qdrant vectors are derived data keyed by chunk, symbol, or file ID and can be rebuilt from these tables
(ADR-0019).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from nexus_common.ids import uuid7
from nexus_knowledge.db import Base
from nexus_service.outbox import OutboxEventMixin

VERSION_STATUSES = ("pending", "processing", "ready", "failed")
CHUNKING_STRATEGIES = ("fixed", "recursive", "token", "markdown")
REPOSITORY_SOURCES = ("git", "archive", "sample")
SYMBOL_KINDS = ("module", "class", "function", "method", "endpoint", "model", "test")
EDGE_KINDS = (
    "IMPORTS",
    "CONTAINS",
    "CALLS",
    "EXTENDS",
    "IMPLEMENTS",
    "EXPOSES",
    "REFERENCES",
    "TESTS",
    "DEPENDS_ON",
)
PROVENANCES = ("static", "inferred")
ECOSYSTEMS = ("pip", "npm", "maven", "gradle")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _uuid(*args: Any, **kwargs: Any) -> Any:
    return mapped_column(UUID(as_uuid=True), *args, **kwargs)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeBase(TimestampMixin, Base):
    __tablename__ = "knowledge_bases"
    __table_args__ = (
        Index(
            "uq_knowledge_bases_workspace_name_active",
            "workspace_id",
            "name",
            unique=True,
            postgresql_where="deleted_at IS NULL",
        ),
        CheckConstraint(
            "chunking_strategy IN ('fixed', 'recursive', 'token', 'markdown')",
            name="chunking_strategy",
        ),
        CheckConstraint("chunk_overlap >= 0 AND chunk_overlap < chunk_size", name="chunk_overlap"),
        Index("ix_knowledge_bases_tenant", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(1000), default="")
    # The embedding model is fixed per knowledge base, so vectors of different models are never mixed.
    embedding_backend: Mapped[str] = mapped_column(String(32))
    embedding_model: Mapped[str] = mapped_column(String(200))
    embedding_dimension: Mapped[int] = mapped_column(Integer)
    collection: Mapped[str] = mapped_column(String(120))
    chunking_strategy: Mapped[str] = mapped_column(String(16))
    chunk_size: Mapped[int] = mapped_column(Integer)
    chunk_overlap: Mapped[int] = mapped_column(Integer)
    score_threshold: Mapped[float] = mapped_column(Float)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_knowledge_base_active", "knowledge_base_id", "deleted_at"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    knowledge_base_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(300))
    # The version answers cite: the newest version that finished ingestion.
    current_version_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("document_versions.id", ondelete="SET NULL", use_alter=True)
    )
    latest_version_number: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()

    knowledge_base: Mapped[KnowledgeBase] = relationship(lazy="raise")


class DocumentVersion(TimestampMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_number"),
        CheckConstraint("status IN ('pending', 'processing', 'ready', 'failed')", name="status"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),
        Index("ix_document_versions_content", "knowledge_base_id", "content_hash"),
        Index("ix_document_versions_status", "status", "updated_at"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    knowledge_base_id: Mapped[uuid.UUID] = _uuid()
    document_id: Mapped[uuid.UUID] = _uuid(ForeignKey("documents.id", ondelete="CASCADE"))
    version_number: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(String(100))
    filename: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    stage: Mapped[str] = mapped_column(String(32), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    character_count: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()

    document: Mapped[Document] = relationship(lazy="raise", foreign_keys=[document_id])


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("version_id", "chunk_index"),
        Index("ix_chunks_document", "document_id"),
    )

    # The chunk ID is also the Qdrant point ID.
    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    knowledge_base_id: Mapped[uuid.UUID] = _uuid()
    document_id: Mapped[uuid.UUID] = _uuid()
    version_id: Mapped[uuid.UUID] = _uuid(ForeignKey("document_versions.id", ondelete="CASCADE"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    section: Mapped[str] = mapped_column(String(500), default="")
    page: Mapped[int | None] = mapped_column(Integer)
    start_offset: Mapped[int] = mapped_column(Integer)
    end_offset: Mapped[int] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer)


class Repository(TimestampMixin, Base):
    """A source code repository in a workspace; each sync produces a new `RepositoryVersion`."""

    __tablename__ = "code_repositories"
    __table_args__ = (
        Index(
            "uq_code_repositories_workspace_name_active",
            "workspace_id",
            "name",
            unique=True,
            postgresql_where="deleted_at IS NULL",
        ),
        CheckConstraint(_in("source_type", REPOSITORY_SOURCES), name="source_type"),
        Index("ix_code_repositories_tenant", "organization_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    name: Mapped[str] = mapped_column(String(120))
    source_type: Mapped[str] = mapped_column(String(16))
    source_url: Mapped[str | None] = mapped_column(String(2000))
    source_ref: Mapped[str | None] = mapped_column(String(255))
    sample_name: Mapped[str | None] = mapped_column(String(64))
    archive_filename: Mapped[str | None] = mapped_column(String(255))
    # The newest version (any status) and the newest version that finished indexing (what reads use).
    latest_version_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="SET NULL", use_alter=True)
    )
    current_version_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="SET NULL", use_alter=True)
    )
    latest_version_number: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()


class RepositoryVersion(TimestampMixin, Base):
    """One indexed snapshot of a repository: status, progress, the stored snapshot, and statistics."""

    __tablename__ = "code_repository_versions"
    __table_args__ = (
        UniqueConstraint("repository_id", "number"),
        CheckConstraint(_in("status", VERSION_STATUSES), name="status"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),
        Index("ix_code_repository_versions_content", "repository_id", "content_hash"),
        Index("ix_code_repository_versions_status", "status", "updated_at"),
    )

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    repository_id: Mapped[uuid.UUID] = _uuid(ForeignKey("code_repositories.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    stage: Mapped[str] = mapped_column(String(32), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    # Uploaded archives wait here until the worker has built the snapshot.
    upload_key: Mapped[str | None] = mapped_column(String(500))
    snapshot_key: Mapped[str | None] = mapped_column(String(500))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    snapshot_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # Set when the snapshot was identical to an earlier ready version, whose analysis this version reuses.
    deduplicated_from_id: Mapped[uuid.UUID | None] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="SET NULL")
    )
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    embedding_backend: Mapped[str | None] = mapped_column(String(32))
    embedding_model: Mapped[str | None] = mapped_column(String(200))
    embedding_dimension: Mapped[int | None] = mapped_column(Integer)
    collection: Mapped[str | None] = mapped_column(String(120))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = _uuid()


class _VersionScoped:
    """Tenant, repository, and version columns shared by the analysis tables."""

    id: Mapped[uuid.UUID] = _uuid(primary_key=True, default=uuid7)
    organization_id: Mapped[uuid.UUID] = _uuid()
    workspace_id: Mapped[uuid.UUID] = _uuid()
    repository_id: Mapped[uuid.UUID] = _uuid()


class CodeFile(_VersionScoped, Base):
    __tablename__ = "code_files"
    __table_args__ = (UniqueConstraint("version_id", "path"),)

    version_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="CASCADE")
    )
    path: Mapped[str] = mapped_column(String(1000))
    language: Mapped[str | None] = mapped_column(String(16))
    # source | test | manifest | config | docs | other
    role: Mapped[str] = mapped_column(String(16))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    line_count: Mapped[int] = mapped_column(Integer)
    # ok | partial (syntax errors; the tree was used as far as it parsed) | not_parsed (no supported grammar)
    parse_status: Mapped[str] = mapped_column(String(16))
    parse_error_count: Mapped[int] = mapped_column(Integer, default=0)
    # The text exactly as stored in the snapshot (decoded as UTF-8 with replacement characters).
    content: Mapped[str] = mapped_column(Text)


class CodeSymbol(_VersionScoped, Base):
    __tablename__ = "code_symbols"
    __table_args__ = (
        CheckConstraint(_in("kind", SYMBOL_KINDS), name="kind"),
        Index("ix_code_symbols_version_kind", "version_id", "kind"),
        Index("ix_code_symbols_version_name", "version_id", "name"),
        Index("ix_code_symbols_file", "file_id"),
    )

    version_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="CASCADE")
    )
    file_id: Mapped[uuid.UUID] = _uuid(ForeignKey("code_files.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = _uuid(ForeignKey("code_symbols.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    qualified_name: Mapped[str] = mapped_column(String(1000))
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    signature: Mapped[str] = mapped_column(String(1000), default="")
    # Kind-specific facts: HTTP method and route of endpoints, ORM framework of models, decorators.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class CodeEdge(_VersionScoped, Base):
    """A relationship; the source depends on the target. Targets outside the repository are named only."""

    __tablename__ = "code_edges"
    __table_args__ = (
        CheckConstraint(_in("kind", EDGE_KINDS), name="kind"),
        CheckConstraint(_in("provenance", PROVENANCES), name="provenance"),
        CheckConstraint("confidence > 0 AND confidence <= 1", name="confidence"),
        CheckConstraint("target_file_id IS NOT NULL OR target_external IS NOT NULL", name="target"),
        Index("ix_code_edges_version_kind", "version_id", "kind"),
        Index("ix_code_edges_target_symbol", "target_symbol_id"),
        Index("ix_code_edges_source_symbol", "source_symbol_id"),
    )

    version_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(16))
    source_file_id: Mapped[uuid.UUID] = _uuid()
    source_symbol_id: Mapped[uuid.UUID | None] = _uuid()
    target_file_id: Mapped[uuid.UUID | None] = _uuid()
    target_symbol_id: Mapped[uuid.UUID | None] = _uuid()
    target_external: Mapped[str | None] = mapped_column(String(300))
    # static: read from the syntax tree; inferred: a heuristic (name matching, naming conventions).
    provenance: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    line: Mapped[int | None] = mapped_column(Integer)


class CodeDependency(_VersionScoped, Base):
    __tablename__ = "code_dependencies"
    __table_args__ = (
        CheckConstraint(_in("ecosystem", ECOSYSTEMS), name="ecosystem"),
        Index("ix_code_dependencies_version", "version_id"),
    )

    version_id: Mapped[uuid.UUID] = _uuid(
        ForeignKey("code_repository_versions.id", ondelete="CASCADE")
    )
    file_id: Mapped[uuid.UUID] = _uuid(ForeignKey("code_files.id", ondelete="CASCADE"))
    manifest_path: Mapped[str] = mapped_column(String(1000))
    ecosystem: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    version_spec: Mapped[str] = mapped_column(String(300), default="")
    # main | dev | optional:<group> | test | provided | ... as declared by the manifest
    scope: Mapped[str] = mapped_column(String(64), default="main")


class OutboxEvent(OutboxEventMixin, Base):
    """Transactional outbox for audit events (ADR-0014)."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending", "next_attempt_at", postgresql_where="published_at IS NULL"
        ),
    )
