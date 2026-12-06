"""Model provider management: CRUD with encrypted credentials, connectivity tests, model discovery."""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_common.ids import uuid7
from nexus_gateway.api.deps import get_session, get_state, require_org
from nexus_gateway.audit import enqueue_audit_event
from nexus_gateway.errors import ProblemError, not_found
from nexus_gateway.models import ModelDeployment, Provider
from nexus_gateway.providers.discovery import discover_models
from nexus_gateway.providers.registry import KIND_DEFAULTS
from nexus_gateway.schemas import (
    CircuitOut,
    DiscoveredModelOut,
    ProviderCreate,
    ProviderOut,
    ProviderTestOut,
    ProviderUpdate,
    validate_provider_settings,
)
from nexus_gateway.security.authz import AuthContext
from nexus_gateway.security.crypto import credential_hint
from nexus_gateway.security.outbound import ensure_destination_allowed, validate_url_syntax
from nexus_gateway.service import GatewayState

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/model-providers", tags=["model-providers"]
)
Session = Annotated[AsyncSession, Depends(get_session)]
State = Annotated[GatewayState, Depends(get_state)]
CanRead = Annotated[AuthContext, Depends(require_org("model:read"))]
CanConfigure = Annotated[AuthContext, Depends(require_org("model:configure"))]


def provider_out(provider: Provider, state: GatewayState, model_count: int) -> ProviderOut:
    snapshot = state.breakers.snapshot(str(provider.id))
    defaults = KIND_DEFAULTS[provider.kind]
    return ProviderOut(
        id=provider.id,
        name=provider.name,
        kind=provider.kind,  # type: ignore[arg-type]
        kind_label=defaults.label,
        base_url=provider.base_url,
        is_local=provider.is_local,
        max_data_classification=provider.max_data_classification,  # type: ignore[arg-type]
        timeout_seconds=provider.timeout_seconds,
        settings=provider.settings or {},
        enabled=provider.enabled,
        has_credential=provider.credential_ciphertext is not None,
        credential_hint=provider.credential_hint,
        simulated=provider.kind == "deterministic",
        verified_integration=defaults.verified,
        circuit=CircuitOut(**snapshot) if snapshot else None,
        model_count=model_count,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


async def _model_counts(session: AsyncSession, organization_id: uuid.UUID) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(ModelDeployment.provider_id, func.count())
        .where(ModelDeployment.organization_id == organization_id)
        .group_by(ModelDeployment.provider_id)
    )
    return {row[0]: row[1] for row in rows}


async def get_provider(
    session: AsyncSession, organization_id: uuid.UUID, provider_id: uuid.UUID
) -> Provider:
    provider = (
        await session.execute(
            select(Provider).where(
                Provider.id == provider_id, Provider.organization_id == organization_id
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise not_found("Model provider not found.")
    return provider


async def _validate_base_url(state: GatewayState, kind: str, base_url: str | None) -> str | None:
    if kind == "deterministic":
        return None
    defaults = KIND_DEFAULTS[kind]
    url = base_url or defaults.default_base_url
    if url is None:
        if defaults.requires_base_url:
            raise ProblemError(
                400, "validation_error", f"{defaults.label} providers require base_url."
            )
        return None
    url = validate_url_syntax(url)
    await ensure_destination_allowed(
        url,
        allow_private=state.settings.allow_private_network_providers,
        allow_loopback=state.settings.allow_loopback_providers,
        require_resolution=False,
    )
    return url


@router.get("", response_model=list[ProviderOut])
async def list_providers(
    organization_id: uuid.UUID, auth: CanRead, session: Session, state: State
) -> list[ProviderOut]:
    providers = (
        await session.execute(
            select(Provider)
            .where(Provider.organization_id == organization_id)
            .order_by(Provider.name)
        )
    ).scalars()
    counts = await _model_counts(session, organization_id)
    return [provider_out(p, state, counts.get(p.id, 0)) for p in providers]


@router.post("", response_model=ProviderOut, status_code=201)
async def create_provider(
    organization_id: uuid.UUID,
    body: ProviderCreate,
    auth: CanConfigure,
    session: Session,
    state: State,
) -> ProviderOut:
    defaults = KIND_DEFAULTS[body.kind]
    base_url = await _validate_base_url(state, body.kind, body.base_url)
    provider = Provider(
        id=uuid7(),
        organization_id=organization_id,
        name=body.name,
        kind=body.kind,
        base_url=base_url,
        is_local=defaults.is_local if body.is_local is None else body.is_local,
        max_data_classification=body.max_data_classification or defaults.max_data_classification,
        timeout_seconds=body.timeout_seconds,
        settings=body.settings,
        enabled=body.enabled,
        created_by=auth.user_id,
    )
    if body.api_key is not None and body.api_key.get_secret_value():
        secret = body.api_key.get_secret_value()
        provider.credential_ciphertext = state.cipher.encrypt(
            secret, organization_id=organization_id, provider_id=provider.id
        )
        provider.credential_hint = credential_hint(secret)
    session.add(provider)
    enqueue_audit_event(
        session,
        action="model_provider.created",
        auth=auth,
        organization_id=organization_id,
        resource_type="model_provider",
        resource_id=provider.id,
        metadata={
            "name": provider.name,
            "kind": provider.kind,
            "base_url": provider.base_url,
            "is_local": provider.is_local,
            "max_data_classification": provider.max_data_classification,
            "key_configured": provider.credential_ciphertext is not None,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(409, "conflict", "A provider with this name already exists.") from exc
    await session.refresh(provider)
    return provider_out(provider, state, 0)


@router.get("/{provider_id}", response_model=ProviderOut)
async def retrieve_provider(
    organization_id: uuid.UUID,
    provider_id: uuid.UUID,
    auth: CanRead,
    session: Session,
    state: State,
) -> ProviderOut:
    provider = await get_provider(session, organization_id, provider_id)
    counts = await _model_counts(session, organization_id)
    return provider_out(provider, state, counts.get(provider.id, 0))


@router.patch("/{provider_id}", response_model=ProviderOut)
async def update_provider(
    organization_id: uuid.UUID,
    provider_id: uuid.UUID,
    body: ProviderUpdate,
    auth: CanConfigure,
    session: Session,
    state: State,
) -> ProviderOut:
    provider = await get_provider(session, organization_id, provider_id)
    changes: dict[str, Any] = {}
    fields = body.changes(exclude={"api_key", "clear_api_key"})
    if "base_url" in fields:
        # null restores the kind's default endpoint (or none for cloud kinds that do not need one).
        fields["base_url"] = await _validate_base_url(state, provider.kind, fields["base_url"])
    if "settings" in fields:
        try:
            validate_provider_settings(provider.kind, fields["settings"])
        except ValueError as exc:
            raise ProblemError(400, "validation_error", str(exc)) from exc
    for field, value in fields.items():
        if getattr(provider, field) != value:
            changes[field] = {"from": getattr(provider, field), "to": value}
            setattr(provider, field, value)
    if body.clear_api_key and provider.credential_ciphertext is not None:
        provider.credential_ciphertext = provider.credential_hint = None
        changes["credential"] = "cleared"
    elif body.api_key is not None and body.api_key.get_secret_value():
        secret = body.api_key.get_secret_value()
        provider.credential_ciphertext = state.cipher.encrypt(
            secret, organization_id=organization_id, provider_id=provider.id
        )
        provider.credential_hint = credential_hint(secret)
        changes["credential"] = "replaced"
    if changes:
        enqueue_audit_event(
            session,
            action="model_provider.updated",
            auth=auth,
            organization_id=organization_id,
            resource_type="model_provider",
            resource_id=provider.id,
            metadata={"changes": changes},
        )
        try:
            await session.commit()
        except IntegrityError as exc:
            raise ProblemError(
                409, "conflict", "A provider with this name already exists."
            ) from exc
        await session.refresh(provider)
    counts = await _model_counts(session, organization_id)
    return provider_out(provider, state, counts.get(provider.id, 0))


@router.delete("/{provider_id}", status_code=204)
async def delete_provider(
    organization_id: uuid.UUID,
    provider_id: uuid.UUID,
    auth: CanConfigure,
    session: Session,
    state: State,
) -> Response:
    provider = await get_provider(session, organization_id, provider_id)
    enqueue_audit_event(
        session,
        action="model_provider.deleted",
        auth=auth,
        organization_id=organization_id,
        resource_type="model_provider",
        resource_id=provider.id,
        metadata={"name": provider.name, "kind": provider.kind},
    )
    await session.delete(provider)
    await session.commit()
    state.breakers.reset(str(provider_id))
    return Response(status_code=204)


def _api_key(state: GatewayState, provider: Provider) -> str | None:
    if not provider.credential_ciphertext:
        return None
    return state.cipher.decrypt(
        provider.credential_ciphertext,
        organization_id=provider.organization_id,
        provider_id=provider.id,
    )


@router.post("/{provider_id}/test", response_model=ProviderTestOut)
async def test_provider(
    organization_id: uuid.UUID,
    provider_id: uuid.UUID,
    auth: CanConfigure,
    session: Session,
    state: State,
) -> ProviderTestOut:
    provider = await get_provider(session, organization_id, provider_id)
    if provider.base_url:
        await ensure_destination_allowed(
            provider.base_url,
            allow_private=state.settings.allow_private_network_providers,
            allow_loopback=state.settings.allow_loopback_providers,
        )
    started = time.perf_counter()
    try:
        found = await discover_models(provider, _api_key(state, provider), state.http)
    except ProblemError as error:
        return ProviderTestOut(
            reachable=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
            models_found=0,
            detail=error.detail,
        )
    return ProviderTestOut(
        reachable=True,
        latency_ms=int((time.perf_counter() - started) * 1000),
        models_found=len(found),
        detail="The provider responded."
        if provider.base_url or provider.kind == "deterministic"
        else "Catalog only: cloud credentials are not verified until a request is made.",
    )


@router.get("/{provider_id}/discover", response_model=list[DiscoveredModelOut])
async def discover(
    organization_id: uuid.UUID,
    provider_id: uuid.UUID,
    auth: CanConfigure,
    session: Session,
    state: State,
) -> list[DiscoveredModelOut]:
    provider = await get_provider(session, organization_id, provider_id)
    if provider.base_url:
        await ensure_destination_allowed(
            provider.base_url,
            allow_private=state.settings.allow_private_network_providers,
            allow_loopback=state.settings.allow_loopback_providers,
        )
    configured = set(
        (
            await session.execute(
                select(ModelDeployment.provider_model).where(
                    ModelDeployment.provider_id == provider.id
                )
            )
        ).scalars()
    )
    found = await discover_models(provider, _api_key(state, provider), state.http)
    return [
        DiscoveredModelOut(
            provider_model=m.provider_model,
            display_name=m.display_name,
            source=m.source,
            model_type=m.model_type,
            loaded=m.loaded,
            context_window=m.context_window,
            max_output_tokens=m.max_output_tokens,
            supports_streaming=m.supports_streaming,
            supports_tools=m.supports_tools,
            supports_structured_output=m.supports_structured_output,
            supports_vision=m.supports_vision,
            input_cost_per_million=m.input_cost_per_million,
            output_cost_per_million=m.output_cost_per_million,
            already_configured=m.provider_model in configured,
        )
        for m in found
    ]
