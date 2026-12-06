"""Sandbox runner HTTP API (ADR-0030): sandboxes, files, patches, allowlisted command runs."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_sandbox import services
from nexus_sandbox.api.deps import EXECUTE, READ, authorize, get_runtime, get_session, owned_sandbox
from nexus_sandbox.models import FileChange, Sandbox, SandboxRun
from nexus_sandbox.schemas import (
    DiffOut,
    FileChangeOut,
    FileOut,
    FileWrite,
    PatchIn,
    PatchOut,
    RunCreate,
    RunOut,
    SandboxCreate,
    SandboxOut,
    TreeOut,
)
from nexus_service.authz import extract_credential

router = APIRouter(prefix="/api/v1/sandboxes", tags=["sandboxes"])
Session = Annotated[AsyncSession, Depends(get_session)]
_LIST_LIMIT = 100
_RUNS_LIMIT = 200


def _sandbox_out(sandbox: Sandbox) -> SandboxOut:
    return SandboxOut.model_validate(sandbox, from_attributes=True)


def _change_out(change: FileChange) -> FileChangeOut:
    return FileChangeOut.model_validate(change, from_attributes=True)


@router.post(
    "",
    response_model=SandboxOut,
    status_code=201,
    responses={200: {"model": SandboxOut, "description": "The execution's existing sandbox."}},
)
async def create_sandbox(
    request: Request, response: Response, session: Session, body: SandboxCreate
) -> SandboxOut:
    """Create a sandbox from a repository snapshot (fetched with the caller's credential).

    Idempotent per execution: while the execution has a live sandbox, it is returned with status 200.
    """
    auth = await authorize(request, EXECUTE, workspace_id=body.workspace_id)
    sandbox, created = await services.create_sandbox(
        get_runtime(request), session, auth, body, extract_credential(request)
    )
    if not created:
        response.status_code = 200
    return _sandbox_out(sandbox)


@router.get("", response_model=list[SandboxOut])
async def list_sandboxes(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    execution_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[SandboxOut]:
    """The workspace's most recent sandboxes (up to 100), newest first."""
    auth = await authorize(request, READ, workspace_id=workspace_id)
    query = select(Sandbox).where(
        Sandbox.organization_id == auth.organization_id, Sandbox.workspace_id == workspace_id
    )
    if execution_id is not None:
        query = query.where(Sandbox.execution_id == execution_id)
    rows = await session.scalars(query.order_by(Sandbox.created_at.desc()).limit(_LIST_LIMIT))
    return [_sandbox_out(row) for row in rows]


@router.get("/{sandbox_id}", response_model=SandboxOut)
async def get_sandbox(request: Request, session: Session, sandbox_id: uuid.UUID) -> SandboxOut:
    sandbox, _ = await owned_sandbox(request, session, sandbox_id, READ)
    return _sandbox_out(sandbox)


@router.delete("/{sandbox_id}", status_code=204)
async def delete_sandbox(request: Request, session: Session, sandbox_id: uuid.UUID) -> Response:
    """Remove the container and mark the sandbox destroyed (idempotent)."""
    sandbox, auth = await owned_sandbox(request, session, sandbox_id, EXECUTE)
    await services.destroy(get_runtime(request), session, auth, sandbox)
    return Response(status_code=204)


@router.get("/{sandbox_id}/tree", response_model=TreeOut)
async def get_tree(request: Request, session: Session, sandbox_id: uuid.UUID) -> TreeOut:
    """Files and directories of the workspace (without .git); symbolic links are listed, never followed."""
    sandbox, _ = await owned_sandbox(request, session, sandbox_id, READ)
    await session.commit()
    return await services.tree(get_runtime(request), sandbox)


@router.get("/{sandbox_id}/files", response_model=FileOut)
async def get_file(
    request: Request,
    session: Session,
    sandbox_id: uuid.UUID,
    path: Annotated[str, Query(min_length=1, max_length=1024)],
) -> FileOut:
    """A UTF-8 text file of at most 1 MiB, relative to the repository root."""
    sandbox, _ = await owned_sandbox(request, session, sandbox_id, READ)
    await session.commit()
    return await services.read_file(get_runtime(request), sandbox, path)


@router.put("/{sandbox_id}/files", response_model=FileChangeOut)
async def put_file(
    request: Request, session: Session, sandbox_id: uuid.UUID, body: FileWrite
) -> FileChangeOut:
    """Create or replace a text file (parent directories are created)."""
    sandbox, auth = await owned_sandbox(request, session, sandbox_id, EXECUTE)
    change = await services.write_file(get_runtime(request), session, auth, sandbox, body)
    return _change_out(change)


@router.post("/{sandbox_id}/patch", response_model=PatchOut)
async def apply_patch(
    request: Request, session: Session, sandbox_id: uuid.UUID, body: PatchIn
) -> PatchOut:
    """Apply a unified diff with `git apply` after `git apply --check`; a patch that does not apply is rejected."""
    sandbox, auth = await owned_sandbox(request, session, sandbox_id, EXECUTE)
    changes = await services.apply_patch(get_runtime(request), session, auth, sandbox, body.patch)
    return PatchOut(files=[_change_out(c) for c in changes])


@router.get("/{sandbox_id}/diff", response_model=DiffOut)
async def get_diff(request: Request, session: Session, sandbox_id: uuid.UUID) -> DiffOut:
    """Unified diff of the workspace against the base snapshot commit (truncated to the output limit)."""
    sandbox, _ = await owned_sandbox(request, session, sandbox_id, READ)
    await session.commit()
    services.require_ready(sandbox)
    diff, _ = await services.compute_diff(get_runtime(request), sandbox)
    return diff


@router.get("/{sandbox_id}/runs", response_model=list[RunOut])
async def list_runs(request: Request, session: Session, sandbox_id: uuid.UUID) -> list[RunOut]:
    """Command runs of the sandbox (up to 200), newest first."""
    sandbox, _ = await owned_sandbox(request, session, sandbox_id, READ)
    rows = await session.scalars(
        select(SandboxRun)
        .where(SandboxRun.sandbox_id == sandbox.id)
        .order_by(SandboxRun.created_at.desc(), SandboxRun.id.desc())
        .limit(_RUNS_LIMIT)
    )
    return [RunOut.model_validate(row, from_attributes=True) for row in rows]


@router.post("/{sandbox_id}/runs", response_model=RunOut, status_code=201)
async def create_run(
    request: Request, session: Session, sandbox_id: uuid.UUID, body: RunCreate
) -> RunOut:
    """Run an allowlisted command: `tests` (pytest, JUnit cases), `security_scan` (Bandit findings), `diff`, or
    `commit` (with `message`). Output is untrusted text, truncated; a timed-out command reports `timed_out`."""
    sandbox, auth = await owned_sandbox(request, session, sandbox_id, EXECUTE)
    run = await services.run_command(get_runtime(request), session, auth, sandbox, body)
    return RunOut.model_validate(run, from_attributes=True)
