"""Model deployments: organization management and the workspace-scoped list of invocable models."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from nexus_gateway.api.deps import authorize, get_session, require_org
from nexus_gateway.api.providers import get_provider
from nexus_gateway.audit import enqueue_audit_event
from nexus_gateway.errors import ProblemError, not_found
from nexus_gateway.models import ModelDeployment
from nexus_gateway.providers.discovery import detect_capabilities
from nexus_gateway.providers.registry import classification_permits
from nexus_gateway.schemas import (
    InvocableModelOut,
    ModelCreate,
    ModelOut,
    ModelUpdate,
    ProviderSummary,
)
from nexus_gateway.security.authz import AuthContext

router = APIRouter(tags=["models"])
Session = Annotated[AsyncSession, Depends(get_session)]
CanRead = Annotated[AuthContext, Depends(require_org("model:read"))]
CanConfigure = Annotated[AuthContext, Depends(require_org("model:configure"))]
_PREFIX = "/api/v1/organizations/{organization_id}/models"


def model_out(model: ModelDeployment) -> ModelOut:
    provider = model.provider
    return ModelOut(
        id=model.id,
        alias=model.alias,
        display_name=model.display_name,
        provider_model=model.provider_model,
        provider=ProviderSummary(
            id=provider.id,
            name=provider.name,
            kind=provider.kind,  # type: ignore[arg-type]
            is_local=provider.is_local,
            max_data_classification=provider.max_data_classification,  # type: ignore[arg-type]
            enabled=provider.enabled,
        ),
        supports_streaming=model.supports_streaming,
        supports_tools=model.supports_tools,
        supports_structured_output=model.supports_structured_output,
        supports_vision=model.supports_vision,
        context_window=model.context_window,
        max_output_tokens=model.max_output_tokens,
        input_cost_per_million=model.input_cost_per_million,
        output_cost_per_million=model.output_cost_per_million,
        cost_basis=model.cost_basis,  # type: ignore[arg-type]
        quality_score=model.quality_score,
        priority=model.priority,
        approved=model.approved,
        enabled=model.enabled,
        rpm_limit=model.rpm_limit,
        max_retries=model.max_retries,
        default_reasoning_effort=model.default_reasoning_effort,  # type: ignore[arg-type]
        simulated=provider.kind == "deterministic",
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


async def _get_model(
    session: AsyncSession, organization_id: uuid.UUID, model_id: uuid.UUID
) -> ModelDeployment:
    model = (
        await session.execute(
            select(ModelDeployment)
            .where(
                ModelDeployment.id == model_id, ModelDeployment.organization_id == organization_id
            )
            .options(joinedload(ModelDeployment.provider))
        )
    ).scalar_one_or_none()
    if model is None:
        raise not_found("Model not found.")
    return model


@router.get(_PREFIX, response_model=list[ModelOut])
async def list_models(
    organization_id: uuid.UUID, auth: CanRead, session: Session
) -> list[ModelOut]:
    rows = await session.execute(
        select(ModelDeployment)
        .where(ModelDeployment.organization_id == organization_id)
        .options(joinedload(ModelDeployment.provider))
        .order_by(ModelDeployment.priority, ModelDeployment.alias)
    )
    return [model_out(m) for m in rows.scalars().unique()]


@router.post(_PREFIX, response_model=ModelOut, status_code=201)
async def create_model(
    organization_id: uuid.UUID, body: ModelCreate, auth: CanConfigure, session: Session
) -> ModelOut:
    provider = await get_provider(session, organization_id, body.provider_id)
    detected = detect_capabilities(provider.kind, body.provider_model)
    explicit = body.model_dump(exclude_unset=True, exclude_none=True)

    def pick(field: str, default: Any) -> Any:
        return explicit.get(field, detected.get(field, default))

    input_cost = Decimal(pick("input_cost_per_million", Decimal(0)))
    output_cost = Decimal(pick("output_cost_per_million", Decimal(0)))
    priced = input_cost > 0 or output_cost > 0
    default_basis = (
        ("operational_estimate" if provider.is_local else "provider_price") if priced else "none"
    )
    model = ModelDeployment(
        organization_id=organization_id,
        provider_id=provider.id,
        alias=body.alias,
        provider_model=body.provider_model,
        display_name=body.display_name or body.provider_model,
        supports_streaming=pick("supports_streaming", True),
        supports_tools=pick("supports_tools", False),
        supports_structured_output=pick("supports_structured_output", False),
        supports_vision=pick("supports_vision", False),
        context_window=pick("context_window", 8192),
        max_output_tokens=pick("max_output_tokens", 2048),
        input_cost_per_million=input_cost,
        output_cost_per_million=output_cost,
        cost_basis=body.cost_basis or default_basis,
        quality_score=body.quality_score,
        priority=body.priority,
        approved=body.approved,
        enabled=body.enabled,
        rpm_limit=body.rpm_limit,
        max_retries=body.max_retries,
        default_reasoning_effort=body.default_reasoning_effort,
    )
    model.provider = provider
    session.add(model)
    enqueue_audit_event(
        session,
        action="model.created",
        auth=auth,
        organization_id=organization_id,
        resource_type="model",
        resource_id=model.alias,
        metadata={
            "alias": model.alias,
            "provider": provider.name,
            "provider_model": model.provider_model,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", f"A model with alias {body.alias!r} already exists."
        ) from exc
    return model_out(await _get_model(session, organization_id, model.id))


@router.patch(_PREFIX + "/{model_id}", response_model=ModelOut)
async def update_model(
    organization_id: uuid.UUID,
    model_id: uuid.UUID,
    body: ModelUpdate,
    auth: CanConfigure,
    session: Session,
) -> ModelOut:
    model = await _get_model(session, organization_id, model_id)
    changes: dict[str, Any] = {}
    for field, value in body.changes().items():  # null clears rpm_limit / default_reasoning_effort
        if getattr(model, field) != value:
            changes[field] = {"from": getattr(model, field), "to": value}
            setattr(model, field, value)
    if changes:
        enqueue_audit_event(
            session,
            action="model.updated",
            auth=auth,
            organization_id=organization_id,
            resource_type="model",
            resource_id=model.alias,
            metadata={"changes": changes},
        )
        await session.commit()
    return model_out(await _get_model(session, organization_id, model_id))


@router.delete(_PREFIX + "/{model_id}", status_code=204)
async def delete_model(
    organization_id: uuid.UUID, model_id: uuid.UUID, auth: CanConfigure, session: Session
) -> Response:
    model = await _get_model(session, organization_id, model_id)
    enqueue_audit_event(
        session,
        action="model.deleted",
        auth=auth,
        organization_id=organization_id,
        resource_type="model",
        resource_id=model.alias,
        metadata={"alias": model.alias},
    )
    await session.delete(model)
    await session.commit()
    return Response(status_code=204)


@router.get("/api/v1/llm/models", response_model=list[InvocableModelOut])
async def invocable_models(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[InvocableModelOut]:
    """Models the caller may use in this workspace (enabled and permitted for its data classification)."""
    auth = await authorize(request, "model:invoke", workspace_id=workspace_id)
    organization_id, _workspace_id, classification = auth.workspace_scope()
    rows = await session.execute(
        select(ModelDeployment)
        .where(
            ModelDeployment.organization_id == organization_id,
            ModelDeployment.enabled.is_(True),
        )
        .options(joinedload(ModelDeployment.provider))
        .order_by(ModelDeployment.priority, ModelDeployment.alias)
    )
    return [
        InvocableModelOut(
            alias=m.alias,
            display_name=m.display_name,
            provider_kind=m.provider.kind,  # type: ignore[arg-type]
            provider_name=m.provider.name,
            is_local=m.provider.is_local,
            simulated=m.provider.kind == "deterministic",
            supports_streaming=m.supports_streaming,
            supports_tools=m.supports_tools,
            supports_structured_output=m.supports_structured_output,
            context_window=m.context_window,
            max_output_tokens=m.max_output_tokens,
            cost_basis=m.cost_basis,  # type: ignore[arg-type]
            input_cost_per_million=m.input_cost_per_million,
            output_cost_per_million=m.output_cost_per_million,
            default_reasoning_effort=m.default_reasoning_effort,  # type: ignore[arg-type]
            approved=m.approved,
        )
        for m in rows.scalars().unique()
        if m.provider.enabled
        and classification_permits(m.provider.max_data_classification, classification)
    ]
