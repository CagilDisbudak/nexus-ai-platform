"""Shared FastAPI dependencies: state, sessions, authorization, and tenant-checked lookups.

Resources are loaded by ID first and then authorized against the organization and workspace that own them.
A caller outside that workspace receives the same 404 as for a resource that does not exist.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_knowledge.models import (
    Document,
    DocumentVersion,
    KnowledgeBase,
    OutboxEvent,
    Repository,
)
from nexus_knowledge.state import KnowledgeState
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import ProblemError, not_found, permission_denied
from nexus_service.outbox import enqueue_audit_event

READ = "knowledge:read"
MANAGE = "knowledge:manage"
QUERY = "knowledge:query"
READ_REPOSITORY = "repository:read"
MANAGE_REPOSITORY = "repository:manage"


def get_state(request: Request) -> KnowledgeState:
    state: KnowledgeState = request.app.state.knowledge
    return state


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with get_state(request).sessions() as session:
        yield session


def audit(session: AsyncSession, *, auth: AuthContext, **fields: Any) -> None:
    enqueue_audit_event(session, OutboxEvent, auth=auth, **fields)


_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


async def authorize(
    request: Request,
    permission: str,
    *,
    workspace_id: uuid.UUID,
    organization_id: uuid.UUID | None = None,
    feature: str | None = None,
) -> AuthContext:
    """The caller's context after the permission check; `feature` also requires that feature flag."""
    state = get_state(request)
    auth = await state.authorizer.authorize(
        extract_credential(request), organization_id=organization_id, workspace_id=workspace_id
    )
    if auth.workspace_id != workspace_id or (
        organization_id is not None and auth.organization_id != organization_id
    ):
        raise not_found()
    if not auth.has(permission):
        if auth.organization_id is not None:
            async with state.sessions() as session, session.begin():
                audit(
                    session,
                    auth=auth,
                    action="authorization.denied",
                    organization_id=auth.organization_id,
                    workspace_id=auth.workspace_id,
                    outcome="denied",
                    metadata={
                        "permission": permission,
                        "method": request.method,
                        "path": request.url.path,
                    },
                )
        raise permission_denied(permission)
    settings = state.settings
    if (
        settings.embedding_backend == "bedrock"
        and _RANK.get(auth.data_classification or "restricted", 3)
        > _RANK[settings.bedrock_max_classification]
    ):
        # Bedrock embeddings send document and query text to AWS (ADR-0043).
        raise ProblemError(
            403,
            "classification_not_permitted",
            "This installation embeds text with Amazon Bedrock, which this workspace's data classification does not "
            f"permit (allowed up to {settings.bedrock_max_classification}).",
        )
    if (
        feature is not None
        and auth.organization_id is not None
        and not await state.authorizer.feature_enabled(auth.organization_id, workspace_id, feature)
    ):
        raise ProblemError(
            403, "feature_disabled", f"This feature is turned off for the workspace ({feature})."
        )
    return auth


async def knowledge_base_for(
    request: Request, session: AsyncSession, knowledge_base_id: uuid.UUID, permission: str
) -> tuple[KnowledgeBase, AuthContext]:
    kb = await session.get(KnowledgeBase, knowledge_base_id)
    if kb is None or kb.deleted_at is not None:
        raise not_found("Knowledge base not found.")
    auth = await authorize(
        request, permission, workspace_id=kb.workspace_id, organization_id=kb.organization_id
    )
    return kb, auth


async def document_for(
    request: Request, session: AsyncSession, document_id: uuid.UUID, permission: str
) -> tuple[Document, AuthContext]:
    document = await session.get(Document, document_id)
    if document is None or document.deleted_at is not None:
        raise not_found("Document not found.")
    auth = await authorize(
        request,
        permission,
        workspace_id=document.workspace_id,
        organization_id=document.organization_id,
    )
    return document, auth


async def version_for(
    request: Request, session: AsyncSession, version_id: uuid.UUID, permission: str
) -> tuple[DocumentVersion, Document, AuthContext]:
    version = await session.get(DocumentVersion, version_id)
    if version is None:
        raise not_found("Version not found.")
    document, auth = await document_for(request, session, version.document_id, permission)
    return version, document, auth


async def repository_for(
    request: Request, session: AsyncSession, repository_id: uuid.UUID, permission: str
) -> tuple[Repository, AuthContext]:
    repository = await session.get(Repository, repository_id)
    if repository is None or repository.deleted_at is not None:
        raise not_found("Repository not found.")
    auth = await authorize(
        request,
        permission,
        workspace_id=repository.workspace_id,
        organization_id=repository.organization_id,
    )
    return repository, auth


def credential_headers(request: Request) -> dict[str, str]:
    """The caller's credential, forwarded to the LLM gateway so their own permissions apply."""
    api_key = request.headers.get("x-api-key")
    if api_key:
        return {"X-API-Key": api_key.strip()}
    authorization = request.headers.get("authorization")
    if authorization:
        return {"Authorization": authorization}
    raise ProblemError(401, "not_authenticated", "Authentication credentials were not provided.")
