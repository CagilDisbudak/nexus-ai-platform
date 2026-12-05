"""Process health probes and per-organization provider health (circuit state, latency)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from nexus_gateway import __version__
from nexus_gateway.api.deps import get_session, get_state, require_org
from nexus_gateway.models import ModelDeployment, Provider
from nexus_gateway.security.authz import AuthContext
from nexus_gateway.service import GatewayState

router = APIRouter(tags=["health"])
Session = Annotated[AsyncSession, Depends(get_session)]
State = Annotated[GatewayState, Depends(get_state)]


@router.get("/health/live", include_in_schema=False)
async def live() -> dict[str, str]:
    return {"status": "up"}


@router.get("/health/ready", include_in_schema=False)
async def ready(request: Request) -> JSONResponse:
    state = get_state(request)
    try:
        async with state.sessions() as session:
            await session.execute(text("SELECT 1"))
            revision = (
                await session.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one_or_none()
    except Exception as exc:  # noqa: BLE001 - reported as an unhealthy dependency
        return JSONResponse({"status": "down", "database": type(exc).__name__}, status_code=503)
    return JSONResponse({"status": "up", "version": __version__, "schema_revision": revision})


@router.get("/api/v1/organizations/{organization_id}/model-health")
async def model_health(
    organization_id: uuid.UUID,
    auth: Annotated[AuthContext, Depends(require_org("model:read"))],
    session: Session,
    state: State,
) -> dict[str, Any]:
    providers = (
        await session.execute(
            select(Provider)
            .where(Provider.organization_id == organization_id)
            .order_by(Provider.name)
        )
    ).scalars()
    models = (
        (
            await session.execute(
                select(ModelDeployment)
                .where(ModelDeployment.organization_id == organization_id)
                .options(joinedload(ModelDeployment.provider))
                .order_by(ModelDeployment.alias)
            )
        )
        .scalars()
        .unique()
    )
    return {
        "scope": "process",
        "note": "Circuit and latency statistics are kept per gateway process.",
        "providers": [
            {
                "id": str(p.id),
                "name": p.name,
                "kind": p.kind,
                "enabled": p.enabled,
                "circuit": state.breakers.snapshot(str(p.id))
                or {"state": "closed", "consecutive_failures": 0},
            }
            for p in providers
        ],
        "models": [
            {
                "id": str(m.id),
                "alias": m.alias,
                "provider": m.provider.name,
                **state.latency.snapshot(str(m.id)),
            }
            for m in models
        ],
    }
