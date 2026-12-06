"""Process-wide dependencies of the API, created in the application lifespan."""

from __future__ import annotations

from dataclasses import dataclass

from nexus_agents.jobs import JobQueue
from nexus_agents.runtime import Runtime


@dataclass
class AgentsState:
    rt: Runtime
    jobs: JobQueue
