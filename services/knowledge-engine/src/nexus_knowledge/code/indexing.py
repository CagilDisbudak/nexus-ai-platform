"""Repository indexing job (ADR-0031), run by the Celery worker like document ingestion (ADR-0018).

Stages: ``fetch`` (clone, read the uploaded archive, or read the bundled sample) → ``snapshot`` (normalize,
pack, hash, deduplicate, store) → ``parse`` (Tree-sitter) → ``graph`` (resolve and persist files, symbols,
edges, dependencies) → ``embed`` (semantic search vectors) → ``ready``.

The job is idempotent per version: it claims the version with one conditional UPDATE (duplicate deliveries
do nothing), a run that already stored its snapshot resumes from it, and the analysis rows and vectors of the
version are replaced as a whole. A snapshot identical to an earlier ready version of the same repository is
not analyzed again: the new version records `deduplicated_from_id` and reuses that analysis. Transient
failures (object store, Qdrant, embedding model, unreachable Git host) return the version to the queue until
the attempt budget is spent; permanent ones fail it with a stable error code.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from nexus_common.ids import uuid7
from nexus_knowledge.code.analysis import analyze, file_role, is_manifest, language_for
from nexus_knowledge.code.drafts import FileAnalysis
from nexus_knowledge.code.graph import build_graph
from nexus_knowledge.code.manifests import DependencyDraft, parse_manifest
from nexus_knowledge.code.snapshot import (
    Snapshot,
    SnapshotLimits,
    SourceError,
    manifest_hash,
    pack,
    read_archive,
    read_directory,
    unpack,
)
from nexus_knowledge.code.sources import clone_repository, sample_directory
from nexus_knowledge.config import Settings
from nexus_knowledge.embeddings import EmbeddingError, get_embedder
from nexus_knowledge.graph_store import GraphIndexError, GraphStore
from nexus_knowledge.ingestion import IngestionDeps, Outcome
from nexus_knowledge.models import (
    CodeDependency,
    CodeEdge,
    CodeFile,
    CodeSymbol,
    OutboxEvent,
    Repository,
    RepositoryVersion,
)
from nexus_knowledge.storage import (
    ObjectStoreError,
    repository_prefix,
    snapshot_key,
    upload_prefix,
)
from nexus_knowledge.vectors import CODE_KEYWORD_FIELDS, ScopedPoint, TenantScope, VectorIndexError
from nexus_service.outbox import enqueue_audit_event, system_actor

logger = structlog.get_logger("nexus.code.indexing")
WORKER_ACTOR = system_actor("knowledge-worker")
MAX_ATTEMPTS = 5
_EMBED_BATCH = 64
_TRANSIENT = (ObjectStoreError, VectorIndexError, EmbeddingError, GraphIndexError)
_SYMBOL_CHUNK_KINDS = ("endpoint", "model", "class", "function", "method", "test")
_CHUNK_LINES = 60
_CHUNK_CHARACTERS = 1500
_FILE_CHUNK_CHARACTERS = 6000


def code_collection(backend: str, model: str, dimension: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", f"{backend}_{model}".lower()).strip("_")
    return f"nexus_code_{slug[:80]}_{dimension}"


def snapshot_limits(settings: Settings) -> SnapshotLimits:
    return SnapshotLimits(
        max_files=settings.code_max_files,
        max_file_bytes=settings.code_max_file_bytes,
        max_total_bytes=settings.code_max_snapshot_bytes,
        max_extracted_bytes=settings.code_max_extracted_bytes,
    )


# Version state ------------------------------------------------------------------------------------------
def _claim(session: Session, version_id: uuid.UUID, stale_seconds: int) -> bool:
    claimed = session.execute(
        text(
            "UPDATE code_repository_versions SET status = 'processing', stage = 'fetch', progress = 5, "
            "attempts = attempts + 1, processing_started_at = now(), error_code = NULL, "
            "error_message = NULL, updated_at = now() "
            "WHERE id = :id AND (status = 'pending' OR (status = 'processing' AND "
            "processing_started_at < now() - make_interval(secs => :stale))) RETURNING id"
        ),
        {"id": version_id, "stale": stale_seconds},
    ).first()
    return claimed is not None


def _progress(deps: IngestionDeps, version_id: uuid.UUID, stage: str, progress: int) -> None:
    with deps.sessions() as session, session.begin():
        session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version_id, RepositoryVersion.status == "processing")
            .values(stage=stage, progress=progress)
        )


def _audit(session: Session, version: RepositoryVersion, action: str, **fields: Any) -> None:
    enqueue_audit_event(
        session,
        OutboxEvent,
        actor=WORKER_ACTOR,
        action=action,
        organization_id=version.organization_id,
        workspace_id=version.workspace_id,
        resource_type="repository",
        resource_id=version.repository_id,
        **fields,
    )


def _fail(deps: IngestionDeps, version: RepositoryVersion, code: str, message: str) -> None:
    with deps.sessions() as session, session.begin():
        result = session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version.id, RepositoryVersion.status == "processing")
            .values(
                status="failed",
                stage="failed",
                error_code=code,
                error_message=message[:500],
                completed_at=datetime.now(UTC),
            )
        )
        if result.rowcount:  # type: ignore[attr-defined]
            _audit(
                session,
                version,
                "repository.indexing_failed",
                outcome="failure",
                metadata={"version": version.number, "error_code": code},
            )
    logger.warning("repository_indexing_failed", version_id=str(version.id), error_code=code)


def _requeue(deps: IngestionDeps, version: RepositoryVersion, error: Exception) -> Outcome:
    if version.attempts >= MAX_ATTEMPTS:
        _fail(
            deps,
            version,
            "temporary_failure",
            f"Indexing failed {version.attempts} times because a dependency was unavailable: {error}",
        )
        return "failed"
    with deps.sessions() as session, session.begin():
        session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version.id, RepositoryVersion.status == "processing")
            .values(
                status="pending",
                stage="queued",
                progress=0,
                error_code="retrying",
                error_message=f"Waiting to retry: {error}"[:500],
            )
        )
    logger.warning(
        "repository_indexing_retry", version_id=str(version.id), attempts=version.attempts
    )
    return "retry"


def index_repository_version(deps: IngestionDeps, version_id: uuid.UUID) -> Outcome:
    with deps.sessions() as session, session.begin():
        if not _claim(session, version_id, deps.settings.stale_ingestion_seconds):
            return "skipped"
        version, repository = session.execute(
            select(RepositoryVersion, Repository)
            .join(Repository, Repository.id == RepositoryVersion.repository_id)
            .where(RepositoryVersion.id == version_id)
        ).one()
    if repository.deleted_at is not None:
        _fail(deps, version, "deleted", "The repository was deleted.")
        return "failed"
    try:
        return _run(deps, version, repository)
    except SourceError as exc:
        if exc.retryable:
            return _requeue(deps, version, exc)
        _fail(deps, version, exc.code, exc.message)
        return "failed"
    except _TRANSIENT as exc:
        return _requeue(deps, version, exc)
    except Exception as exc:
        logger.error("repository_indexing_crashed", version_id=str(version.id), exc_info=exc)
        _fail(deps, version, "internal_error", "Indexing failed unexpectedly; sync again to retry.")
        return "failed"


# Pipeline -------------------------------------------------------------------------------------------------
def _fetch(
    deps: IngestionDeps, version: RepositoryVersion, repository: Repository
) -> tuple[Snapshot, str | None]:
    settings = deps.settings
    limits = snapshot_limits(settings)
    if repository.source_type == "git":
        with tempfile.TemporaryDirectory(prefix="nexus-clone-") as workdir:
            checkout, commit = clone_repository(
                repository.source_url or "", repository.source_ref, Path(workdir), settings
            )
            _progress(deps, version.id, "snapshot", 15)
            return read_directory(checkout, limits), commit
    if repository.source_type == "sample":
        return read_directory(
            sample_directory(settings, repository.sample_name or ""), limits
        ), None
    if version.upload_key is None:
        raise SourceError("missing_upload", "The uploaded archive is no longer available.")
    return read_archive(deps.store.get(version.upload_key), limits), None


def _stored_snapshot(deps: IngestionDeps, version: RepositoryVersion) -> Snapshot:
    files = unpack(deps.store.get(version.snapshot_key or ""))
    if manifest_hash(files) != version.content_hash:
        raise SourceError("integrity_error", "The stored snapshot does not match its content hash.")
    return Snapshot(files, version.content_hash or "", dict(version.stats.get("skipped", {})))


def _run(deps: IngestionDeps, version: RepositoryVersion, repository: Repository) -> Outcome:
    if version.snapshot_key and version.content_hash:
        snapshot = _stored_snapshot(deps, version)
        commit = version.commit_sha
    else:
        snapshot, commit = _fetch(deps, version, repository)
        _progress(deps, version.id, "snapshot", 20)
        duplicate = _duplicate_of(deps, version, snapshot.content_hash)
        if duplicate is not None:
            project_version(deps.sessions, deps.graph, repository, duplicate.id)
            return _complete_duplicate(deps, version, duplicate, commit)
        key = snapshot_key(
            version.organization_id,
            version.workspace_id,
            version.repository_id,
            snapshot.content_hash,
        )
        archive = pack(snapshot)
        deps.store.put(key, archive, "application/gzip")
        with deps.sessions() as session, session.begin():
            session.execute(
                update(RepositoryVersion)
                .where(RepositoryVersion.id == version.id)
                .values(
                    snapshot_key=key,
                    content_hash=snapshot.content_hash,
                    snapshot_bytes=len(archive),
                    commit_sha=commit,
                    stats={"skipped": snapshot.skipped},
                )
            )
        _discard_upload(deps, version)
    _progress(deps, version.id, "parse", 30)
    files, analyses, manifests = _parse(deps, version.id, snapshot)
    _progress(deps, version.id, "graph", 60)
    graph = build_graph(analyses, set(snapshot.files), manifests)
    stats = _persist(deps, version, files, analyses, manifests, graph)
    stats["skipped"] = snapshot.skipped
    stats["unresolved_calls"] = graph.unresolved_calls
    _progress(deps, version.id, "embed", 75)
    embedding = _embed(deps, version)
    stats["search_chunks"] = embedding.pop("chunks")
    stats["search_truncated"] = embedding.pop("truncated")
    project_version(deps.sessions, deps.graph, repository, version.id)
    return _complete(deps, version, snapshot, commit, stats, embedding)


def _duplicate_of(
    deps: IngestionDeps, version: RepositoryVersion, content_hash: str
) -> RepositoryVersion | None:
    with deps.sessions() as session:
        return session.execute(
            select(RepositoryVersion)
            .where(
                RepositoryVersion.repository_id == version.repository_id,
                RepositoryVersion.organization_id == version.organization_id,
                RepositoryVersion.content_hash == content_hash,
                RepositoryVersion.status == "ready",
                RepositoryVersion.deduplicated_from_id.is_(None),
                RepositoryVersion.id != version.id,
            )
            .order_by(RepositoryVersion.number.desc())
            .limit(1)
        ).scalar_one_or_none()


def _discard_upload(deps: IngestionDeps, version: RepositoryVersion) -> None:
    if version.upload_key is None:
        return
    try:
        deps.store.delete_prefix(
            upload_prefix(
                version.organization_id, version.workspace_id, version.repository_id, version.id
            )
        )
    except ObjectStoreError as exc:  # an orphaned upload is harmless; the purge removes it later
        logger.warning("repository_upload_not_deleted", version_id=str(version.id), error=str(exc))


def _make_current(session: Session, version: RepositoryVersion) -> None:
    repository = session.execute(
        select(Repository).where(Repository.id == version.repository_id).with_for_update()
    ).scalar_one()
    current = None
    if repository.current_version_id is not None:
        current = session.execute(
            select(RepositoryVersion.number).where(
                RepositoryVersion.id == repository.current_version_id
            )
        ).scalar_one_or_none()
    if repository.deleted_at is None and (current is None or version.number > current):
        repository.current_version_id = version.id


def _complete_duplicate(
    deps: IngestionDeps,
    version: RepositoryVersion,
    duplicate: RepositoryVersion,
    commit: str | None,
) -> Outcome:
    with deps.sessions() as session, session.begin():
        result = session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version.id, RepositoryVersion.status == "processing")
            .values(
                status="ready",
                stage="ready",
                progress=100,
                content_hash=duplicate.content_hash,
                snapshot_key=duplicate.snapshot_key,
                snapshot_bytes=duplicate.snapshot_bytes,
                commit_sha=commit or duplicate.commit_sha,
                deduplicated_from_id=duplicate.id,
                stats={**duplicate.stats, "deduplicated_from_version": duplicate.number},
                embedding_backend=duplicate.embedding_backend,
                embedding_model=duplicate.embedding_model,
                embedding_dimension=duplicate.embedding_dimension,
                collection=duplicate.collection,
                completed_at=datetime.now(UTC),
            )
        )
        if not result.rowcount:  # type: ignore[attr-defined]
            return "failed"  # deleted while it was processed
        _make_current(session, version)
        _audit(
            session,
            version,
            "repository.indexed",
            metadata={"version": version.number, "deduplicated_from_version": duplicate.number},
        )
    _discard_upload(deps, version)
    logger.info("repository_version_deduplicated", version_id=str(version.id))
    return "ready"


def _parse(
    deps: IngestionDeps, version_id: uuid.UUID, snapshot: Snapshot
) -> tuple[list[dict[str, Any]], dict[str, FileAnalysis], dict[str, list[DependencyDraft]]]:
    files: list[dict[str, Any]] = []
    analyses: dict[str, FileAnalysis] = {}
    manifests: dict[str, list[DependencyDraft]] = {}
    total = len(snapshot.files)
    for position, (path, data) in enumerate(snapshot.files.items(), start=1):
        content = data.decode("utf-8", errors="replace").replace("\x00", "�")
        language = language_for(path)
        status, errors = "not_parsed", 0
        if language is not None:
            try:
                analysis = analyze(path, data)
            except Exception as exc:  # noqa: BLE001 - one file's failure must not stop the repository
                logger.warning("code_file_not_analyzed", path=path, error=type(exc).__name__)
                status, errors = "failed", 1
            else:
                if analysis is not None:
                    analyses[path] = analysis
                    errors = analysis.error_count
                    status = "partial" if errors else "ok"
        if is_manifest(path):
            manifests[path] = parse_manifest(path, content)
        files.append(
            {
                "path": path,
                "language": language,
                "role": file_role(path, language),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "line_count": content.count("\n")
                + (0 if content.endswith("\n") or not content else 1),
                "parse_status": status,
                "parse_error_count": errors,
                "content": content,
            }
        )
        if position % 250 == 0:
            _progress(deps, version_id, "parse", 30 + int(30 * position / total))
    return files, analyses, manifests


def _persist(
    deps: IngestionDeps,
    version: RepositoryVersion,
    files: list[dict[str, Any]],
    analyses: dict[str, FileAnalysis],
    manifests: dict[str, list[DependencyDraft]],
    graph: Any,
) -> dict[str, Any]:
    tenant = {
        "organization_id": version.organization_id,
        "workspace_id": version.workspace_id,
        "repository_id": version.repository_id,
        "version_id": version.id,
    }
    file_ids = {row["path"]: uuid7() for row in files}
    symbol_ids: dict[tuple[str, int], uuid.UUID] = {}
    symbol_rows: list[dict[str, Any]] = []
    for path, analysis in analyses.items():
        for index in range(len(analysis.symbols)):
            symbol_ids[(path, index)] = uuid7()
        for index, symbol in enumerate(analysis.symbols):
            details = dict(symbol.details)
            if symbol.decorators:
                details["decorators"] = symbol.decorators
            if symbol.exported:
                details["exported"] = True
            symbol_rows.append(
                {
                    **tenant,
                    "id": symbol_ids[(path, index)],
                    "file_id": file_ids[path],
                    "parent_id": symbol_ids[(path, symbol.parent)]
                    if symbol.parent is not None
                    else None,
                    "kind": symbol.kind,
                    "name": symbol.name[:300],
                    "qualified_name": symbol.qualified_name[:1000],
                    "start_line": symbol.start_line,
                    "end_line": symbol.end_line,
                    "signature": symbol.signature[:1000],
                    "details": details,
                }
            )
    edge_rows = [
        {
            **tenant,
            "id": uuid7(),
            "kind": edge.kind,
            "source_file_id": file_ids[edge.source_path],
            "source_symbol_id": symbol_ids.get((edge.source_path, edge.source_symbol))
            if edge.source_symbol is not None
            else None,
            "target_file_id": file_ids.get(edge.target_path) if edge.target_path else None,
            "target_symbol_id": symbol_ids.get((edge.target_path, edge.target_symbol))
            if edge.target_path and edge.target_symbol is not None
            else None,
            "target_external": edge.target_external,
            "provenance": edge.provenance,
            "confidence": edge.confidence,
            "line": edge.line,
        }
        for edge in graph.edges
        if edge.target_path is None or edge.target_path in file_ids
    ]
    dependency_rows = [
        {
            **tenant,
            "id": uuid7(),
            "file_id": file_ids[path],
            "manifest_path": path,
            "ecosystem": dependency.ecosystem,
            "name": dependency.name[:300],
            "version_spec": dependency.version_spec,
            "scope": dependency.scope[:64],
        }
        for path, dependencies in manifests.items()
        for dependency in dependencies
    ]
    with deps.sessions() as session, session.begin():
        for model in (CodeEdge, CodeDependency, CodeSymbol, CodeFile):
            session.execute(delete(model).where(model.version_id == version.id))
        session.execute(
            insert(CodeFile), [{**tenant, "id": file_ids[row["path"]], **row} for row in files]
        )
        for table, rows in (
            (CodeSymbol, symbol_rows),
            (CodeDependency, dependency_rows),
            (CodeEdge, edge_rows),
        ):
            for start in range(0, len(rows), 1000):
                session.execute(insert(table), rows[start : start + 1000])
    languages: dict[str, int] = {}
    for row in files:
        if row["language"]:
            languages[row["language"]] = languages.get(row["language"], 0) + 1
    symbols: dict[str, int] = {}
    for row in symbol_rows:
        symbols[row["kind"]] = symbols.get(row["kind"], 0) + 1
    edges: dict[str, int] = {}
    for row in edge_rows:
        edges[row["kind"]] = edges.get(row["kind"], 0) + 1
    return {
        "files": len(files),
        "languages": languages,
        "symbols": symbols,
        "edges": edges,
        "dependencies": len(dependency_rows),
        "parse_errors": sum(1 for row in files if row["parse_status"] in {"partial", "failed"}),
        "entry_points": [
            {"path": path, "line": entry.line, "kind": entry.kind, "detail": entry.detail}
            for path, analysis in analyses.items()
            for entry in analysis.entry_points
        ][:100],
    }


def chunk_text(path: str, symbol: CodeSymbol, lines: list[str]) -> str:
    body = "\n".join(
        lines[symbol.start_line - 1 : min(symbol.end_line, symbol.start_line - 1 + _CHUNK_LINES)]
    )
    header = (
        f"{path}:{symbol.start_line}-{symbol.end_line}\n{symbol.kind} {symbol.qualified_name}\n"
    )
    if symbol.signature and symbol.signature != symbol.qualified_name:
        header += f"{symbol.signature}\n"
    if symbol.kind == "endpoint":
        header += f"handler {symbol.details.get('handler') or 'unknown'}\n"
    return (header + body)[:_CHUNK_CHARACTERS]


def _embed(deps: IngestionDeps, version: RepositoryVersion) -> dict[str, Any]:
    settings = deps.settings
    embedder = get_embedder(settings)
    collection = code_collection(embedder.backend, embedder.model, embedder.dimension)
    scope = TenantScope(version.organization_id, version.workspace_id)
    with deps.sessions() as session:
        files = {
            row.id: row
            for row in session.execute(
                select(CodeFile).where(CodeFile.version_id == version.id)
            ).scalars()
        }
        symbols = list(
            session.execute(
                select(CodeSymbol).where(
                    CodeSymbol.version_id == version.id, CodeSymbol.kind.in_(_SYMBOL_CHUNK_KINDS)
                )
            ).scalars()
        )
    symbols.sort(key=lambda s: (_SYMBOL_CHUNK_KINDS.index(s.kind), s.start_line))
    line_cache: dict[uuid.UUID, list[str]] = {}
    chunks: list[tuple[uuid.UUID, str, dict[str, str | int]]] = []
    for symbol in symbols:
        file = files[symbol.file_id]
        lines = line_cache.setdefault(file.id, file.content.splitlines())
        chunks.append(
            (symbol.id, chunk_text(file.path, symbol, lines),
             {"kind": "symbol", "file_id": str(file.id), "symbol_id": str(symbol.id)})
        )  # fmt: skip
    for file in sorted(files.values(), key=lambda f: f.path):
        if file.content.strip() and len(file.content) <= _FILE_CHUNK_CHARACTERS:
            chunks.append(
                (file.id, f"{file.path}\n{file.content}", {"kind": "file", "file_id": str(file.id)})
            )
    truncated = len(chunks) > settings.code_max_search_chunks
    chunks = chunks[: settings.code_max_search_chunks]
    vectors: list[list[float]] = []
    for start in range(0, len(chunks), _EMBED_BATCH):
        batch = chunks[start : start + _EMBED_BATCH]
        vectors.extend(embedder.embed_documents([chunk[1] for chunk in batch]))
        _progress(
            deps, version.id, "embed", 75 + int(20 * (start + len(batch)) / max(len(chunks), 1))
        )
    deps.index.ensure_collection(collection, embedder.dimension, CODE_KEYWORD_FIELDS)
    deps.index.delete_where(collection, scope, "version_id", version.id)
    base = {"repository_id": str(version.repository_id), "version_id": str(version.id)}
    points = [
        ScopedPoint(point_id=chunk[0], vector=vector, payload={**base, **chunk[2]})
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    for start in range(0, len(points), 256):
        deps.index.upsert_scoped(collection, scope, points[start : start + 256])
    return {
        "embedding_backend": embedder.backend,
        "embedding_model": embedder.model,
        "embedding_dimension": embedder.dimension,
        "collection": collection,
        "chunks": len(chunks),
        "truncated": truncated,
    }


def _complete(
    deps: IngestionDeps,
    version: RepositoryVersion,
    snapshot: Snapshot,
    commit: str | None,
    stats: dict[str, Any],
    embedding: dict[str, Any],
) -> Outcome:
    with deps.sessions() as session, session.begin():
        result = session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version.id, RepositoryVersion.status == "processing")
            .values(
                status="ready",
                stage="ready",
                progress=100,
                stats=stats,
                commit_sha=commit,
                error_code=None,
                error_message=None,
                completed_at=datetime.now(UTC),
                **embedding,
            )
        )
        if not result.rowcount:  # type: ignore[attr-defined]
            return "failed"  # deleted while it was processed
        _make_current(session, version)
        _audit(
            session,
            version,
            "repository.indexed",
            metadata={
                "version": version.number,
                "files": stats["files"],
                "symbols": sum(stats["symbols"].values()),
                "edges": sum(stats["edges"].values()),
                "content_hash": snapshot.content_hash,
            },
        )
    logger.info("repository_version_ready", version_id=str(version.id), files=stats["files"])
    return "ready"


def project_version(
    sessions: sessionmaker[Session],
    graph: GraphStore | None,
    repository: Repository,
    data_version_id: uuid.UUID,
) -> None:
    """Project a version's code graph into Neo4j when configured (CODE-003, ADR-0034).

    `data_version_id` is the version whose rows hold the analysis (a deduplicated version reuses an earlier one).
    The projection replaces the repository's previous one.
    """
    if graph is None:
        return
    with sessions() as session:
        files = (
            session.execute(
                select(CodeFile)
                .where(CodeFile.version_id == data_version_id)
                .order_by(CodeFile.path)
            )
            .scalars()
            .all()
        )
        symbols = (
            session.execute(select(CodeSymbol).where(CodeSymbol.version_id == data_version_id))
            .scalars()
            .all()
        )
        edges = (
            session.execute(select(CodeEdge).where(CodeEdge.version_id == data_version_id))
            .scalars()
            .all()
        )
        dependencies = (
            session.execute(
                select(CodeDependency).where(CodeDependency.version_id == data_version_id)
            )
            .scalars()
            .all()
        )
    counts = graph.project_repository(
        TenantScope(repository.organization_id, repository.workspace_id),
        repository_id=repository.id,
        repository_name=repository.name,
        version_id=data_version_id,
        files=[
            {
                "id": str(f.id),
                "path": f.path,
                "name": f.path.rsplit("/", 1)[-1],
                "language": f.language,
                "role": f.role,
                "size": f.size,
                "line_count": f.line_count,
                "parse_status": f.parse_status,
            }
            for f in files
        ],
        symbols=[
            {
                "id": str(s.id),
                "file_id": str(s.file_id),
                "parent_id": str(s.parent_id) if s.parent_id else None,
                "kind": s.kind,
                "method": s.kind == "method",
                "name": s.name,
                "qualified_name": s.qualified_name,
                "start_line": s.start_line,
                "end_line": s.end_line,
                "signature": s.signature,
            }
            for s in symbols
        ],
        edges=[
            {
                "kind": e.kind,
                "source_file_id": str(e.source_file_id),
                "source_symbol_id": str(e.source_symbol_id) if e.source_symbol_id else None,
                "target_file_id": str(e.target_file_id) if e.target_file_id else None,
                "target_symbol_id": str(e.target_symbol_id) if e.target_symbol_id else None,
                "target_external": e.target_external,
                "provenance": e.provenance,
                "confidence": e.confidence,
                "line": e.line,
            }
            for e in edges
        ],
        dependencies=[
            {
                "name": d.name,
                "ecosystem": d.ecosystem,
                "version_spec": d.version_spec,
                "scope": d.scope,
                "manifest_path": d.manifest_path,
            }
            for d in dependencies
        ],
    )
    logger.info("code_graph_projected", repository_id=str(repository.id), **counts)


def purge_repository(deps: IngestionDeps, repository_id: uuid.UUID) -> bool:
    """Remove a deleted repository's vectors, stored snapshots and uploads, then its rows. Safe to repeat."""
    with deps.sessions() as session:
        repository = session.get(Repository, repository_id)
        if repository is None or repository.deleted_at is None:
            return False
        collections = set(
            session.execute(
                select(RepositoryVersion.collection).where(
                    RepositoryVersion.repository_id == repository.id,
                    RepositoryVersion.collection.is_not(None),
                )
            ).scalars()
        )
    scope = TenantScope(repository.organization_id, repository.workspace_id)
    for collection in collections:
        deps.index.delete_where(str(collection), scope, "repository_id", repository.id)
    if deps.graph is not None:
        deps.graph.delete_repository(scope, repository.id)
    deps.store.delete_prefix(
        repository_prefix(repository.organization_id, repository.workspace_id, repository.id)
    )
    with deps.sessions() as session, session.begin():
        session.execute(delete(Repository).where(Repository.id == repository.id))
    return True


def stale_repository_versions(session: Session, older_than: timedelta) -> list[uuid.UUID]:
    """Pending versions whose job may have been lost, and processing versions whose worker died."""
    cutoff = datetime.now(UTC) - older_than
    rows = session.execute(
        select(RepositoryVersion.id)
        .where(
            ((RepositoryVersion.status == "pending") & (RepositoryVersion.updated_at < cutoff))
            | (
                (RepositoryVersion.status == "processing")
                & (RepositoryVersion.processing_started_at < cutoff)
            )
        )
        .limit(100)
    )
    return list(rows.scalars())
