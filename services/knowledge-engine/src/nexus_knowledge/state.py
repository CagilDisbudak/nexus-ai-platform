"""Process-wide dependencies of the API, created in the application lifespan."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_knowledge.answering import GatewayClient
from nexus_knowledge.config import Settings
from nexus_knowledge.evaluation.delegation import Delegation
from nexus_knowledge.jobs import JobQueue
from nexus_knowledge.retrieval.base import GraphSearch, LexicalSearch
from nexus_knowledge.storage import ObjectStore
from nexus_knowledge.vectors import VectorIndex
from nexus_service.authz import ControlPlaneAuthorizer


class Delegations(Protocol):
    async def delegate(
        self,
        credential: str,
        *,
        workspace_id: uuid.UUID,
        scopes: list[str],
        ttl_seconds: int,
        reference: str,
    ) -> Delegation: ...


@dataclass
class KnowledgeState:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    authorizer: ControlPlaneAuthorizer
    index: VectorIndex
    store: ObjectStore
    jobs: JobQueue
    gateway: GatewayClient
    # Derived indexes of the enterprise profile (ADR-0034); None disables the hybrid and graph strategies.
    delegations: Delegations | None = None
    lexical: LexicalSearch | None = None
    graph: GraphSearch | None = None
