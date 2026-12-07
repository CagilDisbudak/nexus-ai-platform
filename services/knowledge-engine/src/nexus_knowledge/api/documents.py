"""Documents, versions, uploads, retries, and chunks (RAG-003).

Uploads are validated (size, type by content) and hashed before anything is stored. Identical content is
deduplicated: a new document whose content matches the latest version of a document in the same knowledge
base, or a new version identical to the document's latest version, returns the existing record. Concurrent
duplicates are serialized with a transaction-scoped advisory lock (new documents) or a row lock (new
versions). Ingestion runs in the background; clients poll the version's status and progress.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Annotated, Literal

import anyio
import structlog
from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_common.ids import uuid7
from nexus_knowledge.api.deps import (
    MANAGE,
    READ,
    audit,
    document_for,
    get_session,
    get_state,
    knowledge_base_for,
    version_for,
)
from nexus_knowledge.extraction import ExtractionError, detect_media_type, safe_filename
from nexus_knowledge.models import Chunk, Document, DocumentVersion, KnowledgeBase
from nexus_knowledge.schemas import (
    ChunkOut,
    ChunkPage,
    DocumentOut,
    DocumentPage,
    UploadResult,
    VersionOut,
)
from nexus_knowledge.storage import ObjectStoreError, version_key
from nexus_service.authz import AuthContext
from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/knowledge", tags=["documents"])
logger = structlog.get_logger("nexus.documents")
Session = Annotated[AsyncSession, Depends(get_session)]
_READ_CHUNK = 1_048_576


async def _read_upload(file: UploadFile, limit: int) -> bytes:
    data = bytearray()
    while chunk := await file.read(_READ_CHUNK):
        data.extend(chunk)
        if len(data) > limit:
            raise ProblemError(413, "payload_too_large", f"Files are limited to {limit:,} bytes.")
    return bytes(data)


def _validate(filename: str, data: bytes) -> str:
    try:
        return detect_media_type(filename, data)
    except ExtractionError as exc:
        status = 415 if exc.code == "unsupported_type" else 400
        raise ProblemError(status, exc.code, exc.message) from exc


async def _versions(
    session: AsyncSession, document: Document
) -> tuple[VersionOut | None, VersionOut | None]:
    current = latest = None
    if document.current_version_id is not None:
        row = await session.get(DocumentVersion, document.current_version_id)
        current = VersionOut.model_validate(row) if row else None
    latest_row = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id,
                DocumentVersion.version_number == document.latest_version_number,
            )
        )
    ).scalar_one_or_none()
    if latest_row is not None:
        latest = VersionOut.model_validate(latest_row)
    return current, latest


async def document_out(session: AsyncSession, document: Document) -> DocumentOut:
    current, latest = await _versions(session, document)
    return DocumentOut(
        id=document.id,
        knowledge_base_id=document.knowledge_base_id,
        workspace_id=document.workspace_id,
        title=document.title,
        current_version=current,
        latest_version=latest,
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


async def _store_and_enqueue(
    request: Request,
    session: AsyncSession,
    auth: AuthContext,
    kb: KnowledgeBase,
    document: Document,
    *,
    filename: str,
    media_type: str,
    data: bytes,
    content_hash: str,
    action: str,
) -> DocumentVersion:
    state = get_state(request)
    document.latest_version_number += 1
    version = DocumentVersion(
        id=uuid7(),
        organization_id=kb.organization_id,
        workspace_id=kb.workspace_id,
        knowledge_base_id=kb.id,
        document_id=document.id,
        version_number=document.latest_version_number,
        content_hash=content_hash,
        size_bytes=len(data),
        media_type=media_type,
        filename=filename,
        object_key=version_key(
            kb.organization_id,
            kb.workspace_id,
            kb.id,
            document.id,
            document.latest_version_number,
            content_hash,
        ),
        created_by=auth.user_id,
    )
    try:
        await anyio.to_thread.run_sync(state.store.put, version.object_key, data, media_type)
    except ObjectStoreError as exc:
        raise ProblemError(
            503, "object_store_unavailable", "The document store is unavailable."
        ) from exc
    session.add(version)
    audit(
        session,
        auth=auth,
        action=action,
        organization_id=kb.organization_id,
        workspace_id=kb.workspace_id,
        resource_type="document",
        resource_id=document.id,
        metadata={
            "knowledge_base_id": str(kb.id),
            "version": version.version_number,
            "filename": filename,
            "media_type": media_type,
            "size_bytes": len(data),
            "content_hash": content_hash,
        },
    )
    await session.commit()
    # Published after the commit; if publishing fails, the stale-job sweeper re-enqueues the version.
    try:
        await anyio.to_thread.run_sync(
            state.jobs.ingest, version.id, get_request_context().correlation_id
        )
    except Exception as exc:  # noqa: BLE001 - the version stays pending and is picked up by the sweeper
        logger.warning(
            "ingestion_enqueue_failed", version_id=str(version.id), error=type(exc).__name__
        )
    return version


@router.get("/bases/{knowledge_base_id}/documents", response_model=DocumentPage)
async def list_documents(
    request: Request,
    session: Session,
    knowledge_base_id: uuid.UUID,
    status: Literal["pending", "processing", "ready", "failed"] | None = None,
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DocumentPage:
    kb, _ = await knowledge_base_for(request, session, knowledge_base_id, READ)
    query = select(Document).where(
        Document.knowledge_base_id == kb.id, Document.deleted_at.is_(None)
    )
    if status is not None:
        query = query.join(
            DocumentVersion,
            (DocumentVersion.document_id == Document.id)
            & (DocumentVersion.version_number == Document.latest_version_number),
        ).where(DocumentVersion.status == status)
    if search:
        query = query.where(Document.title.ilike(f"%{search.replace('%', '').replace('_', '')}%"))
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.execute(
        query.order_by(Document.updated_at.desc(), Document.id.desc()).limit(limit).offset(offset)
    )
    return DocumentPage(
        count=count, results=[await document_out(session, d) for d in rows.scalars()]
    )


@router.post("/bases/{knowledge_base_id}/documents", response_model=UploadResult, status_code=201)
async def upload_document(
    request: Request,
    response: Response,
    session: Session,
    knowledge_base_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="PDF, DOCX, Markdown, text, HTML, or CSV.")],
    title: Annotated[str | None, Form(max_length=300)] = None,
) -> UploadResult:
    kb, auth = await knowledge_base_for(request, session, knowledge_base_id, MANAGE)
    settings = get_state(request).settings
    filename = safe_filename(file.filename or "document")
    data = await _read_upload(file, settings.max_upload_bytes)
    result = await add_document(
        request, session, kb, auth, filename=filename, data=data, title=title
    )
    if result.deduplicated:
        response.status_code = 200
    return result


async def add_document(
    request: Request,
    session: AsyncSession,
    kb: KnowledgeBase,
    auth: AuthContext,
    *,
    filename: str,
    data: bytes,
    title: str | None,
) -> UploadResult:
    """Validate, deduplicate, store, and enqueue one document (also used by the evaluation sample)."""
    media_type = _validate(filename, data)
    content_hash = hashlib.sha256(data).hexdigest()

    # Serialize uploads of the same content into the same knowledge base.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"{kb.id}:{content_hash}"},
    )
    duplicate = (
        await session.execute(
            select(Document, DocumentVersion)
            .join(
                DocumentVersion,
                (DocumentVersion.document_id == Document.id)
                & (DocumentVersion.version_number == Document.latest_version_number),
            )
            .where(
                Document.knowledge_base_id == kb.id,
                Document.deleted_at.is_(None),
                DocumentVersion.content_hash == content_hash,
            )
            .limit(1)
        )
    ).first()
    if duplicate is not None:
        document, version = duplicate
        result = UploadResult(
            document=await document_out(session, document),
            version=VersionOut.model_validate(version),
            deduplicated=True,
        )
        await session.rollback()  # releases the advisory lock; nothing was written
        return result

    document = Document(
        id=uuid7(),
        organization_id=kb.organization_id,
        workspace_id=kb.workspace_id,
        knowledge_base_id=kb.id,
        title=(title or "").strip() or filename,
        latest_version_number=0,
        created_by=auth.user_id,
    )
    session.add(document)
    version = await _store_and_enqueue(
        request,
        session,
        auth,
        kb,
        document,
        filename=filename,
        media_type=media_type,
        data=data,
        content_hash=content_hash,
        action="document.uploaded",
    )
    await session.refresh(document)
    return UploadResult(
        document=await document_out(session, document),
        version=VersionOut.model_validate(version),
        deduplicated=False,
    )


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(request: Request, session: Session, document_id: uuid.UUID) -> DocumentOut:
    document, _ = await document_for(request, session, document_id, READ)
    return await document_out(session, document)


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(request: Request, session: Session, document_id: uuid.UUID) -> Response:
    """Removes the document from retrieval immediately; vectors and files are purged in the background."""
    document, auth = await document_for(request, session, document_id, MANAGE)
    document.deleted_at = func.now()
    await session.execute(
        update(DocumentVersion)
        .where(
            DocumentVersion.document_id == document.id,
            DocumentVersion.status.in_(("pending", "processing")),
        )
        .values(
            status="failed",
            stage="failed",
            error_code="deleted",
            error_message="The document was deleted.",
        )
    )
    audit(
        session,
        auth=auth,
        action="document.deleted",
        organization_id=document.organization_id,
        workspace_id=document.workspace_id,
        resource_type="document",
        resource_id=document.id,
        metadata={"title": document.title, "knowledge_base_id": str(document.knowledge_base_id)},
    )
    await session.commit()
    await anyio.to_thread.run_sync(get_state(request).jobs.purge_document, document.id)
    return Response(status_code=204)


@router.get("/documents/{document_id}/versions", response_model=list[VersionOut])
async def list_versions(
    request: Request, session: Session, document_id: uuid.UUID
) -> list[VersionOut]:
    document, _ = await document_for(request, session, document_id, READ)
    rows = await session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version_number.desc())
    )
    return [VersionOut.model_validate(version) for version in rows.scalars()]


@router.post("/documents/{document_id}/versions", response_model=UploadResult, status_code=201)
async def upload_version(
    request: Request,
    response: Response,
    session: Session,
    document_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="The new content of the document.")],
) -> UploadResult:
    document, auth = await document_for(request, session, document_id, MANAGE)
    settings = get_state(request).settings
    filename = safe_filename(file.filename or "document")
    data = await _read_upload(file, settings.max_upload_bytes)
    media_type = _validate(filename, data)
    content_hash = hashlib.sha256(data).hexdigest()

    locked = (
        await session.execute(select(Document).where(Document.id == document.id).with_for_update())
    ).scalar_one()
    latest = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == locked.id,
                DocumentVersion.version_number == locked.latest_version_number,
            )
        )
    ).scalar_one_or_none()
    if latest is not None and latest.content_hash == content_hash:
        result = UploadResult(
            document=await document_out(session, locked),
            version=VersionOut.model_validate(latest),
            deduplicated=True,
        )
        await session.rollback()  # releases the row lock; nothing was written
        response.status_code = 200
        return result
    kb = await session.get(KnowledgeBase, locked.knowledge_base_id)
    if kb is None or kb.deleted_at is not None:
        raise ProblemError(404, "not_found", "Knowledge base not found.")
    version = await _store_and_enqueue(
        request,
        session,
        auth,
        kb,
        locked,
        filename=filename,
        media_type=media_type,
        data=data,
        content_hash=content_hash,
        action="document.version_uploaded",
    )
    await session.refresh(locked)
    return UploadResult(
        document=await document_out(session, locked),
        version=VersionOut.model_validate(version),
        deduplicated=False,
    )


@router.post("/versions/{version_id}/retry", response_model=VersionOut, status_code=202)
async def retry_version(request: Request, session: Session, version_id: uuid.UUID) -> VersionOut:
    version, document, auth = await version_for(request, session, version_id, MANAGE)
    if version.status != "failed":
        raise ProblemError(409, "not_retryable", "Only failed versions can be retried.")
    version.status = "pending"
    version.stage = "queued"
    version.progress = 0
    version.error_code = None
    version.error_message = None
    version.attempts = 0
    audit(
        session,
        auth=auth,
        action="document.ingestion_retried",
        organization_id=document.organization_id,
        workspace_id=document.workspace_id,
        resource_type="document",
        resource_id=document.id,
        metadata={"version": version.version_number},
    )
    await session.commit()
    await session.refresh(version)
    try:
        await anyio.to_thread.run_sync(
            get_state(request).jobs.ingest, version.id, get_request_context().correlation_id
        )
    except Exception as exc:  # noqa: BLE001 - picked up by the stale-job sweeper
        logger.warning(
            "ingestion_enqueue_failed", version_id=str(version.id), error=type(exc).__name__
        )
    return VersionOut.model_validate(version)


@router.get("/versions/{version_id}/chunks", response_model=ChunkPage)
async def list_chunks(
    request: Request,
    session: Session,
    version_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ChunkPage:
    version, _, _ = await version_for(request, session, version_id, READ)
    base = select(Chunk).where(
        Chunk.version_id == version.id,
        Chunk.organization_id == version.organization_id,
        Chunk.workspace_id == version.workspace_id,
    )
    count = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = await session.execute(base.order_by(Chunk.chunk_index).limit(limit).offset(offset))
    return ChunkPage(
        count=count, results=[ChunkOut.model_validate(chunk) for chunk in rows.scalars()]
    )
