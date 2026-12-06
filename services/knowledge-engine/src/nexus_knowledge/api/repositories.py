"""Repositories: connection (Git, archive upload, bundled sample), sync, tree, files, symbols, code graph,
change impact, semantic search, summaries, and snapshot archives (CODE-001 to CODE-005, ADR-0031).

`repository:read` covers every read including the snapshot archive (used by the sandbox runner with the
caller's credential); `repository:manage` covers create, sync, and delete. Callers outside the repository's
workspace receive 404. Indexing runs in the background; clients poll the version status.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Annotated, Any, Literal

import anyio
import structlog
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile as StarletteUploadFile

from nexus_common.ids import uuid7
from nexus_knowledge.api.deps import (
    MANAGE_REPOSITORY,
    READ_REPOSITORY,
    audit,
    authorize,
    get_session,
    get_state,
    repository_for,
)
from nexus_knowledge.code import queries
from nexus_knowledge.code.schemas import (
    ArchiveUploadForm,
    FileOut,
    GitSource,
    GraphOut,
    ImpactOut,
    ImpactTarget,
    RepositoryAccepted,
    RepositoryCreate,
    RepositoryOut,
    RepositoryVersionOut,
    SampleSource,
    SearchOut,
    SearchRequest,
    SourceOut,
    SummaryOut,
    SymbolOut,
    SymbolPage,
    TreeFile,
    TreeOut,
)
from nexus_knowledge.code.snapshot import SourceError, archive_kind
from nexus_knowledge.code.sources import (
    ensure_destination_allowed,
    sample_directory,
    validate_git_ref,
    validate_git_url,
)
from nexus_knowledge.extraction import safe_filename
from nexus_knowledge.models import (
    CodeDependency,
    CodeFile,
    CodeSymbol,
    Repository,
    RepositoryVersion,
)
from nexus_knowledge.storage import ObjectStoreError, upload_prefix
from nexus_service.authz import AuthContext
from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError, not_found

router = APIRouter(prefix="/api/v1/knowledge/repositories", tags=["repositories"])
logger = structlog.get_logger("nexus.repositories")
Session = Annotated[AsyncSession, Depends(get_session)]
VersionQuery = Annotated[
    uuid.UUID | None,
    Query(description="A ready version; defaults to the repository's current version."),
]
SymbolKind = Literal["module", "class", "function", "method", "endpoint", "model", "test"]
_READ_CHUNK = 1_048_576
_FILE_COLUMNS = (
    CodeFile.path,
    CodeFile.language,
    CodeFile.role,
    CodeFile.size,
    CodeFile.line_count,
    CodeFile.parse_status,
    CodeFile.parse_error_count,
)


def _inline(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline `$defs` references so the schema can live inside `openapi_extra`."""
    definitions = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            reference = node.get("$ref", "")
            if reference.startswith("#/$defs/"):
                return resolve(definitions[reference.removeprefix("#/$defs/")])
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return dict(resolve(schema))


_CREATE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": _inline(RepositoryCreate.model_json_schema())},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["workspace_id", "name", "file"],
                    "properties": {
                        "workspace_id": {"type": "string", "format": "uuid"},
                        "name": {"type": "string", "minLength": 1, "maxLength": 120},
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "A .zip or .tar.gz archive of the repository (at most 50 MiB).",
                        },
                    },
                }
            },
        },
    }
}


# Helpers ----------------------------------------------------------------------------------------------------
def _source_problem(exc: SourceError) -> ProblemError:
    return ProblemError(400, exc.code, exc.message)


async def _read_upload(file: StarletteUploadFile, limit: int) -> bytes:
    data = bytearray()
    while chunk := await file.read(_READ_CHUNK):
        data.extend(chunk)
        if len(data) > limit:
            raise ProblemError(
                413, "payload_too_large", f"Archives are limited to {limit:,} bytes."
            )
    if archive_kind(bytes(data)) is None:
        raise ProblemError(415, "unsupported_archive", "Upload a .zip or .tar.gz archive.")
    return bytes(data)


async def _version_out(
    session: AsyncSession, version_id: uuid.UUID | None
) -> RepositoryVersionOut | None:
    if version_id is None:
        return None
    version = await session.get(RepositoryVersion, version_id)
    return RepositoryVersionOut.model_validate(version) if version is not None else None


async def repository_out(session: AsyncSession, repository: Repository) -> RepositoryOut:
    return RepositoryOut(
        id=repository.id,
        organization_id=repository.organization_id,
        workspace_id=repository.workspace_id,
        name=repository.name,
        source=SourceOut(
            type=repository.source_type,  # type: ignore[arg-type]
            url=repository.source_url,
            ref=repository.source_ref,
            sample=repository.sample_name,
            filename=repository.archive_filename,
        ),
        latest_version=await _version_out(session, repository.latest_version_id),
        current_version=await _version_out(session, repository.current_version_id),
        created_at=repository.created_at,
        updated_at=repository.updated_at,
    )


async def _check_git(request: Request, url: str, ref: str | None) -> tuple[str, str | None]:
    settings = get_state(request).settings
    try:
        url, ref = validate_git_url(url), validate_git_ref(ref)
        await anyio.to_thread.run_sync(
            lambda: ensure_destination_allowed(
                url,
                allow_private=settings.code_git_allow_private_networks,
                allow_loopback=settings.code_git_allow_loopback,
            )
        )
    except SourceError as exc:
        if not exc.retryable:  # an unresolvable host is checked again by the worker before cloning
            raise _source_problem(exc) from exc
    return url, ref


async def _enqueue(request: Request, version_id: uuid.UUID) -> None:
    # Published after the commit; if publishing fails, the stale-job sweeper re-enqueues the version.
    try:
        await anyio.to_thread.run_sync(
            get_state(request).jobs.index_repository,
            version_id,
            get_request_context().correlation_id,
        )
    except Exception as exc:  # noqa: BLE001 - the version stays pending and is picked up by the sweeper
        logger.warning(
            "repository_enqueue_failed", version_id=str(version_id), error=type(exc).__name__
        )


async def _store_upload(request: Request, version: RepositoryVersion, data: bytes) -> str:
    key = (
        upload_prefix(
            version.organization_id, version.workspace_id, version.repository_id, version.id
        )
        + hashlib.sha256(data).hexdigest()
    )
    try:
        await anyio.to_thread.run_sync(
            get_state(request).store.put, key, data, "application/octet-stream"
        )
    except ObjectStoreError as exc:
        raise ProblemError(
            503, "object_store_unavailable", "The repository store is unavailable."
        ) from exc
    return key


def _new_version(repository: Repository, auth: AuthContext) -> RepositoryVersion:
    repository.latest_version_number += 1
    return RepositoryVersion(
        id=uuid7(),
        organization_id=repository.organization_id,
        workspace_id=repository.workspace_id,
        repository_id=repository.id,
        number=repository.latest_version_number,
        status="pending",
        stage="queued",
        progress=0,
        attempts=0,
        stats={},
        created_by=auth.user_id,
    )


async def _ready_version(
    session: AsyncSession, repository: Repository, version_id: uuid.UUID | None
) -> RepositoryVersion:
    if version_id is not None:
        version = await session.get(RepositoryVersion, version_id)
        if version is None or version.repository_id != repository.id:
            raise not_found("Version not found.")
        if version.status != "ready":
            raise ProblemError(
                409, "version_not_ready", f"Version {version.number} is {version.status}."
            )
        return version
    if repository.current_version_id is None:
        latest = (
            await session.get(RepositoryVersion, repository.latest_version_id)
            if repository.latest_version_id
            else None
        )
        state = f"its latest version is {latest.status}" if latest else "it has no versions"
        raise ProblemError(
            409, "repository_not_ready", f"The repository has no indexed version yet ({state})."
        )
    version = await session.get(RepositoryVersion, repository.current_version_id)
    if version is None:  # pragma: no cover - the foreign key keeps them consistent
        raise not_found("Version not found.")
    return version


# Repositories -------------------------------------------------------------------------------------------------
@router.get("", response_model=list[RepositoryOut])
async def list_repositories(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[RepositoryOut]:
    auth = await authorize(request, READ_REPOSITORY, workspace_id=workspace_id)
    organization_id, _, _ = auth.workspace_scope()
    rows = await session.execute(
        select(Repository)
        .where(
            Repository.organization_id == organization_id,
            Repository.workspace_id == workspace_id,
            Repository.deleted_at.is_(None),
        )
        .order_by(Repository.name)
    )
    return [await repository_out(session, repository) for repository in rows.scalars()]


@router.post(
    "",
    response_model=RepositoryAccepted,
    status_code=202,
    openapi_extra=_CREATE_BODY,
    summary="Connect a repository (Git URL, bundled sample, or uploaded archive)",
)
async def create_repository(request: Request, session: Session) -> RepositoryAccepted:
    """JSON `{workspace_id, name, source: {type: "git", url, ref?} | {type: "sample", name}}`, or a
    multipart upload with `workspace_id`, `name`, and a `.zip`/`.tar.gz` `file`. Returns 202 with the
    repository and its first version, which is indexed in the background."""
    settings = get_state(request).settings
    archive: bytes | None = None
    filename: str | None = None
    upload: StarletteUploadFile | None = None
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        try:
            form = await request.form(max_files=1, max_fields=10)
        except Exception as exc:  # malformed multipart bodies (any parser error)
            raise ProblemError(
                400, "invalid_form", "The multipart body could not be read."
            ) from exc
        attached = form.get("file")
        try:
            form_fields = ArchiveUploadForm.model_validate(
                {"workspace_id": form.get("workspace_id"), "name": form.get("name")}
            )
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        if not isinstance(attached, StarletteUploadFile):
            raise ProblemError(400, "validation_error", "Attach the repository archive as `file`.",
                               errors=[{"field": "file", "code": "missing", "message": "Required."}])  # fmt: skip
        upload = attached
        source: GitSource | SampleSource | None = None
        filename = safe_filename(upload.filename or "repository.zip")
        workspace, name = form_fields.workspace_id, form_fields.name
    else:
        try:
            body = RepositoryCreate.model_validate_json(await request.body())
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        source, workspace, name = body.source, body.workspace_id, body.name
    auth = await authorize(request, MANAGE_REPOSITORY, workspace_id=workspace)
    organization_id, workspace_id, _ = auth.workspace_scope()
    if upload is not None:
        archive = await _read_upload(upload, settings.code_max_archive_bytes)
    url = ref = sample = None
    if isinstance(source, GitSource):
        url, ref = await _check_git(request, source.url, source.ref)
    elif isinstance(source, SampleSource):
        try:
            sample_directory(settings, source.name)
        except SourceError as exc:
            raise _source_problem(exc) from exc
        sample = source.name
    taken = (
        await session.execute(
            select(Repository.id).where(
                Repository.workspace_id == workspace_id,
                Repository.name == name,
                Repository.deleted_at.is_(None),
            )
        )
    ).first()
    if taken is not None:
        raise ProblemError(409, "conflict", f"A repository named {name!r} already exists here.")
    repository = Repository(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        name=name,
        source_type="git" if url else "sample" if sample else "archive",
        source_url=url,
        source_ref=ref,
        sample_name=sample,
        archive_filename=filename,
        latest_version_number=0,
        created_by=auth.user_id,
    )
    version = _new_version(repository, auth)
    if archive is not None:
        version.upload_key = await _store_upload(request, version, archive)
    session.add(repository)
    await session.flush()
    session.add(version)
    await session.flush()
    repository.latest_version_id = version.id
    audit(
        session,
        auth=auth,
        action="repository.created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="repository",
        resource_id=repository.id,
        metadata={
            "name": repository.name,
            "source_type": repository.source_type,
            "url": url,
            "ref": ref,
            "sample": sample,
            "filename": filename,
            "archive_bytes": len(archive) if archive is not None else None,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", f"A repository named {name!r} already exists here."
        ) from exc
    await session.refresh(repository)
    await session.refresh(version)
    accepted = RepositoryAccepted(
        repository=await repository_out(session, repository),
        version=RepositoryVersionOut.model_validate(version),
    )
    await _enqueue(request, version.id)
    return accepted


@router.get("/{repository_id}", response_model=RepositoryOut)
async def get_repository(
    request: Request, session: Session, repository_id: uuid.UUID
) -> RepositoryOut:
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    return await repository_out(session, repository)


@router.delete("/{repository_id}", status_code=204)
async def delete_repository(
    request: Request, session: Session, repository_id: uuid.UUID
) -> Response:
    """Removes the repository from use immediately; snapshots, analysis, and vectors are purged in the
    background."""
    repository, auth = await repository_for(request, session, repository_id, MANAGE_REPOSITORY)
    await session.execute(
        update(RepositoryVersion)
        .where(
            RepositoryVersion.repository_id == repository.id,
            RepositoryVersion.status.in_(("pending", "processing")),
        )
        .values(status="failed", stage="failed", error_code="deleted",
                error_message="The repository was deleted.")
    )  # fmt: skip
    repository.deleted_at = func.now()
    audit(
        session,
        auth=auth,
        action="repository.deleted",
        organization_id=repository.organization_id,
        workspace_id=repository.workspace_id,
        resource_type="repository",
        resource_id=repository.id,
        metadata={"name": repository.name, "source_type": repository.source_type},
    )
    await session.commit()
    await anyio.to_thread.run_sync(get_state(request).jobs.purge_repository, repository.id)
    return Response(status_code=204)


@router.post("/{repository_id}/sync", response_model=RepositoryAccepted, status_code=202)
async def sync_repository(
    request: Request,
    session: Session,
    repository_id: uuid.UUID,
    file: Annotated[
        UploadFile | None,
        File(description="Archive repositories only: the new .zip or .tar.gz archive."),
    ] = None,
) -> RepositoryAccepted:
    """Creates a new version: re-clones the Git ref, re-reads the sample, or indexes a new archive. A snapshot
    identical to an earlier ready version reuses its analysis (`deduplicated_from_id`)."""
    repository, auth = await repository_for(request, session, repository_id, MANAGE_REPOSITORY)
    settings = get_state(request).settings
    archive = None
    if repository.source_type == "archive":
        if file is None:
            raise ProblemError(
                400, "archive_required", "Upload the new archive as `file` to sync it."
            )
        archive = await _read_upload(file, settings.code_max_archive_bytes)
        repository.archive_filename = safe_filename(file.filename or "repository.zip")
    elif file is not None:
        raise ProblemError(400, "unexpected_archive", "Only archive repositories accept an upload.")
    elif repository.source_type == "git":
        await _check_git(request, repository.source_url or "", repository.source_ref)
    locked = (
        await session.execute(
            select(Repository).where(Repository.id == repository.id).with_for_update()
        )
    ).scalar_one()
    running = (
        await session.execute(
            select(RepositoryVersion.number).where(
                RepositoryVersion.repository_id == locked.id,
                RepositoryVersion.status.in_(("pending", "processing")),
            )
        )
    ).first()
    if running is not None:
        raise ProblemError(409, "sync_in_progress", f"Version {running[0]} is still being indexed.")
    version = _new_version(locked, auth)
    if archive is not None:
        version.upload_key = await _store_upload(request, version, archive)
    session.add(version)
    await session.flush()
    locked.latest_version_id = version.id
    audit(
        session,
        auth=auth,
        action="repository.synced",
        organization_id=locked.organization_id,
        workspace_id=locked.workspace_id,
        resource_type="repository",
        resource_id=locked.id,
        metadata={"version": version.number, "source_type": locked.source_type},
    )
    await session.commit()
    await session.refresh(locked)
    await session.refresh(version)
    accepted = RepositoryAccepted(
        repository=await repository_out(session, locked),
        version=RepositoryVersionOut.model_validate(version),
    )
    await _enqueue(request, version.id)
    return accepted


@router.get("/{repository_id}/versions", response_model=list[RepositoryVersionOut])
async def list_versions(
    request: Request, session: Session, repository_id: uuid.UUID
) -> list[RepositoryVersionOut]:
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    rows = await session.execute(
        select(RepositoryVersion)
        .where(
            RepositoryVersion.repository_id == repository.id,
            RepositoryVersion.organization_id == repository.organization_id,
        )
        .order_by(RepositoryVersion.number.desc())
    )
    return [RepositoryVersionOut.model_validate(version) for version in rows.scalars()]


# Analysis reads ---------------------------------------------------------------------------------------------
def _scoped(version: RepositoryVersion, model: Any) -> tuple[Any, ...]:
    return (
        model.version_id == queries.analysis_version_id(version),
        model.organization_id == version.organization_id,
        model.workspace_id == version.workspace_id,
    )


@router.get("/{repository_id}/tree", response_model=TreeOut)
async def get_tree(
    request: Request, session: Session, repository_id: uuid.UUID, version_id: VersionQuery = None
) -> TreeOut:
    """Every file in the snapshot with its language, role (source, test, manifest, config, docs, other), and
    parse status."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    rows = await session.execute(
        select(*_FILE_COLUMNS).where(*_scoped(version, CodeFile)).order_by(CodeFile.path)
    )
    files = [TreeFile(**row._mapping) for row in rows]
    return TreeOut(
        version_id=version.id,
        count=len(files),
        files=files,
        skipped=dict(version.stats.get("skipped", {})),
    )


def _symbol_query(version: RepositoryVersion) -> Any:
    return (
        select(CodeSymbol, CodeFile.path, CodeFile.language)
        .join(CodeFile, CodeFile.id == CodeSymbol.file_id)
        .where(*_scoped(version, CodeSymbol))
    )


def _symbols_out(rows: Any) -> list[SymbolOut]:
    return [
        SymbolOut(
            id=symbol.id, kind=symbol.kind, name=symbol.name, qualified_name=symbol.qualified_name,
            path=path, language=language, start_line=symbol.start_line, end_line=symbol.end_line,
            signature=symbol.signature, parent_id=symbol.parent_id, details=symbol.details,
        )
        for symbol, path, language in rows
    ]  # fmt: skip


@router.get("/{repository_id}/files", response_model=FileOut)
async def get_file(
    request: Request,
    session: Session,
    repository_id: uuid.UUID,
    path: Annotated[str, Query(min_length=1, max_length=1000)],
    version_id: VersionQuery = None,
) -> FileOut:
    """The text of one file (at most 1 MiB, exactly as stored in the snapshot) and the symbols defined in it."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    file = (
        await session.execute(
            select(CodeFile).where(*_scoped(version, CodeFile), CodeFile.path == path)
        )
    ).scalar_one_or_none()
    if file is None:
        raise not_found("File not found in this version.")
    symbols = await session.execute(
        _symbol_query(version).where(CodeSymbol.file_id == file.id).order_by(CodeSymbol.start_line)
    )
    return FileOut(
        version_id=version.id,
        path=file.path,
        language=file.language,
        role=file.role,
        size=file.size,
        line_count=file.line_count,
        parse_status=file.parse_status,
        parse_error_count=file.parse_error_count,
        sha256=file.sha256,
        content=file.content,
        symbols=_symbols_out(symbols),
    )


@router.get("/{repository_id}/symbols", response_model=SymbolPage)
async def list_symbols(
    request: Request,
    session: Session,
    repository_id: uuid.UUID,
    kind: SymbolKind | None = None,
    q: Annotated[
        str | None, Query(max_length=200, description="Matches names and qualified names.")
    ] = None,
    path: Annotated[str | None, Query(max_length=1000)] = None,
    version_id: VersionQuery = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SymbolPage:
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    query = _symbol_query(version)
    if kind is not None:
        query = query.where(CodeSymbol.kind == kind)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        query = query.where(
            or_(
                CodeSymbol.name.ilike(pattern, escape="\\"),
                CodeSymbol.qualified_name.ilike(pattern, escape="\\"),
            )
        )
    if path:
        query = query.where(CodeFile.path == path)
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.execute(
        query.order_by(CodeFile.path, CodeSymbol.start_line, CodeSymbol.id)
        .limit(limit)
        .offset(offset)
    )
    return SymbolPage(count=count, results=_symbols_out(rows))


def _focus(data: queries.GraphData, focus: str) -> set[uuid.UUID]:
    try:
        identifier = uuid.UUID(focus)
    except ValueError:
        file = data.by_path.get(focus)
        if file is None:
            raise not_found("The focus file or symbol was not found in this version.") from None
        return {s.id for s in data.symbols.values() if s.file_id == file.id}
    if identifier in data.symbols:
        return {identifier}
    if identifier in data.files:
        return {s.id for s in data.symbols.values() if s.file_id == identifier}
    raise not_found("The focus file or symbol was not found in this version.")


@router.get("/{repository_id}/graph", response_model=GraphOut)
async def get_graph(
    request: Request,
    session: Session,
    repository_id: uuid.UUID,
    level: Literal["file", "symbol"] = "file",
    focus: Annotated[
        str | None,
        Query(max_length=1000, description="Symbol level: a symbol ID, file ID, or file path."),
    ] = None,
    depth: Annotated[int, Query(ge=1, le=3)] = 1,
    limit: Annotated[int, Query(ge=1, le=queries.MAX_NODES)] = queries.MAX_NODES,
    version_id: VersionQuery = None,
) -> GraphOut:
    """`level=file`: files and manifests with aggregated IMPORTS/REFERENCES edges between files and DEPENDS_ON
    edges to declared dependencies. `level=symbol`: symbols around `focus` (up to `depth` hops in both
    directions) or the most connected symbols. Every edge carries its provenance and confidence."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    data = await queries.load_graph(session, version)
    if level == "file":
        result = await anyio.to_thread.run_sync(queries.file_graph, data, limit)
    else:
        selected = _focus(data, focus) if focus else None
        result = await anyio.to_thread.run_sync(queries.symbol_graph, data, selected, depth, limit)
    result.version_id = version.id
    return result


@router.get("/{repository_id}/impact", response_model=ImpactOut)
async def get_impact(
    request: Request,
    session: Session,
    repository_id: uuid.UUID,
    path: Annotated[str | None, Query(max_length=1000)] = None,
    symbol_id: uuid.UUID | None = None,
    depth: Annotated[int, Query(ge=1, le=3)] = 3,
    version_id: VersionQuery = None,
) -> ImpactOut:
    """Files and symbols that depend on the given file or symbol, transitively (reverse relationships, up to
    `depth`), split into those reached through static relationships only and those that need inferred ones."""
    if (path is None) == (symbol_id is None):
        raise ProblemError(400, "validation_error", "Give exactly one of `path` or `symbol_id`.")
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    data = await queries.load_graph(session, version)
    seeds: set[queries.Node]
    if path is not None:
        file = data.by_path.get(path)
        if file is None:
            raise not_found("File not found in this version.")
        target = ImpactTarget(kind="file", id=str(file.id), path=file.path, name=file.path)
        seeds = {("f", file.id)} | {
            ("s", s.id) for s in data.symbols.values() if s.file_id == file.id
        }
    else:
        symbol = data.symbols.get(symbol_id) if symbol_id else None
        if symbol is None:
            raise not_found("Symbol not found in this version.")
        target = ImpactTarget(
            kind="symbol",
            id=str(symbol.id),
            path=data.files[symbol.file_id].path,
            name=symbol.qualified_name,
        )
        seeds = {("s", s) for s in queries.descendants(data, symbol.id)}
    result = await anyio.to_thread.run_sync(queries.impact, data, target, seeds, depth)
    result.version_id = version.id
    return result


@router.post("/{repository_id}/search", response_model=SearchOut)
async def search_repository(
    request: Request, session: Session, repository_id: uuid.UUID, body: SearchRequest
) -> SearchOut:
    """Semantic code search over symbols (functions, classes, methods, endpoints, models, tests) and small
    files. Vector hits are filtered by tenant, repository, and version, and re-checked in PostgreSQL."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, body.version_id)
    state = get_state(request)
    return await queries.search_code(
        session, state.settings, state.index, version, body.query, top_k=body.top_k,
        score_threshold=body.score_threshold,
    )  # fmt: skip


@router.get("/{repository_id}/summary", response_model=SummaryOut)
async def get_summary(
    request: Request, session: Session, repository_id: uuid.UUID, version_id: VersionQuery = None
) -> SummaryOut:
    """Languages, counts, modules, endpoints, models, tests, dependencies, entry points, configuration files,
    dead-code candidates, parse errors, skipped files, and the limitations of the static analysis."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    data = await queries.load_graph(session, version)
    dependencies = list(
        (
            await session.execute(select(CodeDependency).where(*_scoped(version, CodeDependency)))
        ).scalars()
    )
    return await anyio.to_thread.run_sync(queries.summary, data, version, dependencies)


@router.get(
    "/{repository_id}/archive",
    response_class=Response,
    responses={
        200: {"content": {"application/gzip": {}}, "description": "The snapshot as a tar.gz."}
    },
)
async def get_archive(
    request: Request, session: Session, repository_id: uuid.UUID, version_id: VersionQuery = None
) -> Response:
    """The snapshot of a ready version as a deterministic tar.gz: exactly the files the analysis saw, with
    relative paths and no top-level directory. `X-Nexus-Content-Hash` is the snapshot's content hash."""
    repository, _ = await repository_for(request, session, repository_id, READ_REPOSITORY)
    version = await _ready_version(session, repository, version_id)
    try:
        data = await anyio.to_thread.run_sync(
            get_state(request).store.get, version.snapshot_key or ""
        )
    except ObjectStoreError as exc:
        raise ProblemError(
            503, "object_store_unavailable", "The repository store is unavailable."
        ) from exc
    slug = re.sub(r"[^a-z0-9]+", "-", repository.name.lower()).strip("-") or "repository"
    headers = {
        "Content-Disposition": f'attachment; filename="{slug}-v{version.number}.tar.gz"',
        "X-Nexus-Content-Hash": version.content_hash or "",
        "X-Nexus-Version-Id": str(version.id),
        "Cache-Control": "private, no-store",
    }
    if version.commit_sha:
        headers["X-Nexus-Commit"] = version.commit_sha
    return Response(content=data, media_type="application/gzip", headers=headers)
