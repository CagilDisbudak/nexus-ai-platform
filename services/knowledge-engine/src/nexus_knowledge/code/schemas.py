"""Request and response schemas of the repository (code intelligence) API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from nexus_service.schemas import Strict

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
VersionStatus = Literal["pending", "processing", "ready", "failed"]
Provenance = Literal["static", "inferred"]


class GitSource(Strict):
    type: Literal["git"]
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] = (
        Field(description="An https:// URL of a public Git repository (no embedded credentials).")
    )
    ref: str | None = Field(
        default=None, max_length=200, description="Branch or tag; the default branch when omitted."
    )


class SampleSource(Strict):
    type: Literal["sample"]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] = (
        Field(description="A bundled sample repository, for example `banking-api`.")
    )


class RepositoryCreate(Strict):
    workspace_id: uuid.UUID
    name: Name
    source: Annotated[GitSource | SampleSource, Field(discriminator="type")]


class ArchiveUploadForm(Strict):
    """The form fields of a multipart repository upload (the archive itself is the `file` part)."""

    workspace_id: uuid.UUID
    name: Name


class SourceOut(BaseModel):
    type: Literal["git", "archive", "sample"]
    url: str | None
    ref: str | None
    sample: str | None
    filename: str | None


class RepositoryVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: uuid.UUID
    number: int
    status: VersionStatus
    stage: str
    progress: int
    attempts: int
    error_code: str | None
    error_message: str | None
    commit_sha: str | None
    content_hash: str | None
    snapshot_bytes: int | None
    deduplicated_from_id: uuid.UUID | None = Field(
        description="Set when this snapshot was identical to an earlier version, whose analysis it reuses."
    )
    stats: dict[str, Any]
    embedding_model: str | None
    created_at: datetime
    completed_at: datetime | None


class RepositoryOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    source: SourceOut
    latest_version: RepositoryVersionOut | None = Field(
        description="The newest version, in any status."
    )
    current_version: RepositoryVersionOut | None = Field(
        description="The newest ready version; reads use it unless a version_id is given."
    )
    created_at: datetime
    updated_at: datetime


class RepositoryAccepted(BaseModel):
    repository: RepositoryOut
    version: RepositoryVersionOut


class TreeFile(BaseModel):
    path: str
    language: str | None
    role: str
    size: int
    line_count: int
    parse_status: str
    parse_error_count: int


class TreeOut(BaseModel):
    version_id: uuid.UUID
    count: int
    files: list[TreeFile]
    skipped: dict[str, int] = Field(description="Files left out of the snapshot, by reason.")


class SymbolOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    qualified_name: str
    path: str
    language: str | None
    start_line: int
    end_line: int
    signature: str
    parent_id: uuid.UUID | None
    details: dict[str, Any]


class SymbolPage(BaseModel):
    count: int
    results: list[SymbolOut]


class FileOut(TreeFile):
    version_id: uuid.UUID
    sha256: str
    content: str
    symbols: list[SymbolOut]


class GraphNode(BaseModel):
    id: str
    kind: str
    label: str
    path: str | None
    language: str | None
    line: int | None = None


class GraphEdge(BaseModel):
    source: str
    target: str
    kind: str
    provenance: Provenance
    confidence: float
    weight: int = Field(default=1, description="Number of underlying relationships (file level).")


class GraphOut(BaseModel):
    version_id: uuid.UUID
    level: Literal["file", "symbol"]
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool


class ImpactItem(BaseModel):
    id: str
    kind: str
    name: str
    qualified_name: str | None
    path: str
    line: int | None
    distance: int
    via: list[str] = Field(description="Relationship kinds on the paths that reach this item.")


class ImpactTarget(BaseModel):
    kind: Literal["file", "symbol"]
    id: str
    path: str
    name: str


class ImpactOut(BaseModel):
    version_id: uuid.UUID
    target: ImpactTarget
    depth: int
    static: list[ImpactItem] = Field(description="Reached through static relationships only.")
    inferred: list[ImpactItem] = Field(
        description="Reached only through at least one inferred relationship."
    )
    files: list[str]
    tests: list[ImpactItem]
    endpoints: list[ImpactItem]
    truncated: bool


class SearchRequest(Strict):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    top_k: int = Field(default=10, ge=1, le=50)
    version_id: uuid.UUID | None = None
    score_threshold: float | None = Field(default=None, ge=-1.0, le=1.0)


class SearchHit(BaseModel):
    score: float
    kind: Literal["symbol", "file"]
    path: str
    language: str | None
    start_line: int
    end_line: int
    snippet: str
    symbol: SymbolOut | None


class SearchOut(BaseModel):
    version_id: uuid.UUID
    query: str
    results: list[SearchHit]
    embedding_model: str | None
    embedding_simulated: bool


class LanguageStat(BaseModel):
    language: str
    files: int
    lines: int


class ModuleOut(BaseModel):
    name: str
    files: int
    languages: list[str]


class EndpointOut(BaseModel):
    symbol_id: uuid.UUID
    method: str
    route: str
    framework: str
    handler: str | None
    path: str
    line: int


class ModelOut(BaseModel):
    symbol_id: uuid.UUID
    name: str
    qualified_name: str
    framework: str | None
    path: str
    line: int


class TestsOut(BaseModel):
    count: int
    files: list[str]


class DependencyOut(BaseModel):
    ecosystem: str
    name: str
    version_spec: str
    scope: str
    manifest: str


class EntryPointOut(BaseModel):
    path: str
    line: int
    kind: str
    detail: str


class DeadCodeCandidate(BaseModel):
    symbol_id: uuid.UUID
    kind: str
    name: str
    qualified_name: str
    path: str
    line: int
    inferred_references: int
    reason: str


class ParseErrorOut(BaseModel):
    path: str
    status: str
    errors: int


class SummaryOut(BaseModel):
    repository_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    commit_sha: str | None
    content_hash: str | None
    languages: list[LanguageStat]
    counts: dict[str, Any]
    modules: list[ModuleOut]
    endpoints: list[EndpointOut]
    models: list[ModelOut]
    tests: TestsOut
    dependencies: list[DependencyOut]
    entry_points: list[EntryPointOut]
    configuration_files: list[str]
    dead_code_candidates: list[DeadCodeCandidate] = Field(
        description="Symbols without static references. Candidates only: frameworks, reflection, and external "
        "callers are invisible to static analysis."
    )
    parse_errors: list[ParseErrorOut]
    skipped_files: dict[str, int]
    limitations: list[str]
