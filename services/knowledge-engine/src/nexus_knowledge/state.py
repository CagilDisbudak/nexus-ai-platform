"""Process-wide dependencies of the API, created in the application lifespan."""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_knowledge.answering import GatewayClient
from nexus_knowledge.config import Settings
from nexus_knowledge.jobs import JobQueue
from nexus_knowledge.storage import ObjectStore
from nexus_knowledge.vectors import VectorIndex
from nexus_service.authz import ControlPlaneAuthorizer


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
