"""Long-term memory: inspection, approval, creation, export, deletion (MEM-002 to MEM-004)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents.api.deps import MEMORY_MANAGE, MEMORY_READ, audit, authorize, get_session, owned
from nexus_agents.models import MemoryRecord
from nexus_agents.schemas import MemoryCreate, MemoryExport, MemoryOut, MemoryPage, MemoryReview
from nexus_agents.tools import find_pii
from nexus_common.ids import uuid7
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/agents/memory", tags=["memory"])
Session = Annotated[AsyncSession, Depends(get_session)]


def _visible(auth: AuthContext) -> ColumnElement[bool]:
    """Workspace memories, and the caller's own user-scoped memories."""
    return or_(MemoryRecord.scope == "workspace", MemoryRecord.user_id == auth.user_id)


@router.get("", response_model=MemoryPage)
async def list_memory(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    status: Literal["pending", "approved", "rejected"] | None = None,
    kind: Literal["preference", "insight", "summary", "knowledge"] | None = None,
    q: str | None = Query(default=None, max_length=200),
    include_expired: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MemoryPage:
    auth = await authorize(request, MEMORY_READ, workspace_id=workspace_id)
    query = select(MemoryRecord).where(
        MemoryRecord.organization_id == auth.organization_id,
        MemoryRecord.workspace_id == workspace_id,
        _visible(auth),
    )
    if status:
        query = query.where(MemoryRecord.status == status)
    if kind:
        query = query.where(MemoryRecord.kind == kind)
    if not include_expired:
        query = query.where(
            or_(MemoryRecord.expires_at.is_(None), MemoryRecord.expires_at > datetime.now(UTC))
        )
    if q:
        query = query.where(MemoryRecord.search.op("@@")(func.websearch_to_tsquery("simple", q)))
    count = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = await session.execute(
        query.order_by(MemoryRecord.created_at.desc()).limit(limit).offset(offset)
    )
    return MemoryPage(count=count, results=[MemoryOut.model_validate(r) for r in rows.scalars()])


@router.post("", response_model=MemoryOut, status_code=201)
async def create_memory(
    request: Request, response: Response, session: Session, body: MemoryCreate
) -> MemoryOut:
    """A person adds a memory directly; it is approved by definition. Personal data is refused."""
    auth = await authorize(request, MEMORY_MANAGE, workspace_id=body.workspace_id)
    organization_id, workspace_id, _ = auth.workspace_scope()
    content = " ".join(body.content.split())
    found = find_pii(content)
    if found and body.scope == "workspace":
        raise ProblemError(
            400,
            "personal_data",
            f"Workspace memories must not contain personal data ({', '.join(found)}).",
        )
    digest = hashlib.sha256(content.lower().encode()).hexdigest()
    user_id = auth.user_id if body.scope == "user" else None
    inserted = await session.execute(
        insert(MemoryRecord)
        .values(
            id=uuid7(),
            organization_id=organization_id,
            workspace_id=workspace_id,
            scope=body.scope,
            user_id=user_id,
            kind=body.kind,
            content=content,
            content_hash=digest,
            status="approved",
            source="user",
            expires_at=body.expires_at,
            created_by=auth.user_id,
            reviewed_by=auth.user_id,
            reviewed_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing()
        .returning(MemoryRecord.id)
    )
    new_id = inserted.scalar_one_or_none()
    if new_id is None:  # identical content already stored: deduplicated
        existing = (
            await session.execute(
                select(MemoryRecord).where(
                    MemoryRecord.workspace_id == workspace_id,
                    MemoryRecord.scope == body.scope,
                    MemoryRecord.content_hash == digest,
                    MemoryRecord.user_id.is_(None)
                    if user_id is None
                    else MemoryRecord.user_id == user_id,
                )
            )
        ).scalar_one()
        out = MemoryOut.model_validate(existing)  # before the rollback expires the instance
        await session.rollback()
        response.status_code = 200
        return out
    audit(
        session,
        auth=auth,
        action="memory.created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="memory",
        resource_id=new_id,
        metadata={"kind": body.kind, "scope": body.scope},
    )
    await session.commit()
    record = await session.get(MemoryRecord, new_id)
    return MemoryOut.model_validate(record)


@router.post("/{memory_id}/review", response_model=MemoryOut)
async def review_memory(
    request: Request, session: Session, memory_id: uuid.UUID, body: MemoryReview
) -> MemoryOut:
    record, auth = await owned(request, session, MemoryRecord, memory_id, MEMORY_MANAGE)
    if record.status != "pending":
        raise ProblemError(409, "already_reviewed", f"This memory is already {record.status}.")
    record.status = "approved" if body.decision == "approve" else "rejected"
    record.reviewed_by = auth.user_id
    record.reviewed_at = datetime.now(UTC)
    audit(
        session,
        auth=auth,
        action=f"memory.{record.status}",
        organization_id=record.organization_id,
        workspace_id=record.workspace_id,
        resource_type="memory",
        resource_id=record.id,
        metadata={
            "source_execution_id": str(record.source_execution_id)
            if record.source_execution_id
            else None
        },
    )
    await session.commit()
    return MemoryOut.model_validate(record)


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(request: Request, session: Session, memory_id: uuid.UUID) -> Response:
    record, auth = await owned(request, session, MemoryRecord, memory_id, MEMORY_MANAGE)
    if record.scope == "user" and record.user_id != auth.user_id:
        raise ProblemError(404, "not_found", "Not found.")
    audit(
        session,
        auth=auth,
        action="memory.deleted",
        organization_id=record.organization_id,
        workspace_id=record.workspace_id,
        resource_type="memory",
        resource_id=record.id,
        metadata={"kind": record.kind},
    )
    await session.delete(record)
    await session.commit()
    return Response(status_code=204)


@router.get("/export", response_class=JSONResponse, response_model=MemoryExport)
async def export_memory(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> JSONResponse:
    """Every memory the caller may see, as JSON (MEM-003 export)."""
    auth = await authorize(request, MEMORY_READ, workspace_id=workspace_id)
    rows = await session.execute(
        select(MemoryRecord)
        .where(
            MemoryRecord.organization_id == auth.organization_id,
            MemoryRecord.workspace_id == workspace_id,
            _visible(auth),
        )
        .order_by(MemoryRecord.created_at)
    )
    data = [MemoryOut.model_validate(r).model_dump(mode="json") for r in rows.scalars()]
    return JSONResponse(
        {
            "workspace_id": str(workspace_id),
            "exported_at": datetime.now(UTC).isoformat(),
            "memories": data,
        },
        headers={"Content-Disposition": f'attachment; filename="memory-{workspace_id}.json"'},
    )
