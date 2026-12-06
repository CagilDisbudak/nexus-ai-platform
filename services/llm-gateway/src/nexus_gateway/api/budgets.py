"""Budget management and usage reporting."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Select, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_gateway import budgets as budget_service
from nexus_gateway.api.deps import get_session, require_org
from nexus_gateway.audit import enqueue_audit_event
from nexus_gateway.errors import ProblemError, not_found
from nexus_gateway.models import Budget, UsageRecord
from nexus_gateway.schemas import (
    BudgetCreate,
    BudgetOut,
    BudgetUpdate,
    UsageBucket,
    UsagePage,
    UsageRecordOut,
    UsageSummary,
)
from nexus_gateway.security.authz import AuthContext

router = APIRouter(tags=["budgets-and-usage"])
Session = Annotated[AsyncSession, Depends(get_session)]
CanRead = Annotated[AuthContext, Depends(require_org("model:read"))]
CanConfigure = Annotated[AuthContext, Depends(require_org("model:configure"))]
CanReadUsage = Annotated[AuthContext, Depends(require_org("usage:read"))]
_BUDGETS = "/api/v1/organizations/{organization_id}/budgets"
_USAGE = "/api/v1/organizations/{organization_id}/llm-usage"


async def budget_out(session: AsyncSession, budget: Budget) -> BudgetOut:
    status = await budget_service.budget_status(session, budget)
    return BudgetOut(
        id=budget.id,
        scope=budget.scope,
        user_id=budget.user_id,
        period=budget.period,
        limit_usd=budget.limit_usd,
        enabled=budget.enabled,
        period_start=status.period_start,
        spent_usd=status.spent_usd,
        reserved_usd=status.reserved_usd,
        remaining_usd=status.remaining_usd,
        created_at=budget.created_at,
    )


async def _get_budget(
    session: AsyncSession, organization_id: uuid.UUID, budget_id: uuid.UUID
) -> Budget:
    budget = (
        await session.execute(
            select(Budget).where(Budget.id == budget_id, Budget.organization_id == organization_id)
        )
    ).scalar_one_or_none()
    if budget is None:
        raise not_found("Budget not found.")
    return budget


@router.get(_BUDGETS, response_model=list[BudgetOut])
async def list_budgets(
    organization_id: uuid.UUID, auth: CanRead, session: Session
) -> list[BudgetOut]:
    rows = await session.execute(
        select(Budget)
        .where(Budget.organization_id == organization_id)
        .order_by(Budget.scope, Budget.period)
    )
    return [await budget_out(session, b) for b in rows.scalars()]


@router.post(_BUDGETS, response_model=BudgetOut, status_code=201)
async def create_budget(
    organization_id: uuid.UUID, body: BudgetCreate, auth: CanConfigure, session: Session
) -> BudgetOut:
    budget = Budget(
        organization_id=organization_id,
        scope=body.scope,
        user_id=body.user_id,
        period=body.period,
        limit_usd=body.limit_usd,
        enabled=body.enabled,
        created_by=auth.user_id,
    )
    session.add(budget)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", "A budget with this scope and period already exists."
        ) from exc
    enqueue_audit_event(
        session,
        action="budget.created",
        auth=auth,
        organization_id=organization_id,
        resource_type="budget",
        resource_id=budget.id,
        metadata={
            "scope": body.scope,
            "user_id": body.user_id,
            "period": body.period,
            "limit_usd": body.limit_usd,
        },
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", "A budget with this scope and period already exists."
        ) from exc
    return await budget_out(session, budget)


@router.patch(_BUDGETS + "/{budget_id}", response_model=BudgetOut)
async def update_budget(
    organization_id: uuid.UUID,
    budget_id: uuid.UUID,
    body: BudgetUpdate,
    auth: CanConfigure,
    session: Session,
) -> BudgetOut:
    budget = await _get_budget(session, organization_id, budget_id)
    changes: dict[str, Any] = {}
    for field, value in body.changes().items():
        if getattr(budget, field) != value:
            changes[field] = {"from": getattr(budget, field), "to": value}
            setattr(budget, field, value)
    if changes:
        enqueue_audit_event(
            session,
            action="budget.updated",
            auth=auth,
            organization_id=organization_id,
            resource_type="budget",
            resource_id=budget.id,
            metadata={"changes": changes},
        )
        await session.commit()
    return await budget_out(session, budget)


@router.delete(_BUDGETS + "/{budget_id}", status_code=204)
async def delete_budget(
    organization_id: uuid.UUID, budget_id: uuid.UUID, auth: CanConfigure, session: Session
) -> Response:
    budget = await _get_budget(session, organization_id, budget_id)
    enqueue_audit_event(
        session,
        action="budget.deleted",
        auth=auth,
        organization_id=organization_id,
        resource_type="budget",
        resource_id=budget.id,
        metadata={"scope": budget.scope, "period": budget.period},
    )
    await session.delete(budget)
    await session.commit()
    return Response(status_code=204)


def _filtered(query: Select[Any], organization_id: uuid.UUID, **filters: Any) -> Select[Any]:
    query = query.where(UsageRecord.organization_id == organization_id)
    for column, value in filters.items():
        if value is not None:
            query = query.where(getattr(UsageRecord, column) == value)
    return query


@router.get(_USAGE, response_model=UsagePage)
async def list_usage(
    organization_id: uuid.UUID,
    auth: CanReadUsage,
    session: Session,
    workspace_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    model_alias: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, pattern="^(success|error)$"),
    days: int | None = Query(
        default=None,
        ge=1,
        le=365,
        description="Only records from the last N days (as in the summary).",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> UsagePage:
    filters = {
        "workspace_id": workspace_id,
        "user_id": user_id,
        "model_alias": model_alias,
        "status": status,
    }
    since = datetime.now(UTC) - timedelta(days=days) if days is not None else None

    def scoped(query: Select[Any]) -> Select[Any]:
        query = _filtered(query, organization_id, **filters)
        return query if since is None else query.where(UsageRecord.created_at >= since)

    count = (
        await session.execute(scoped(select(func.count()).select_from(UsageRecord)))
    ).scalar_one()
    rows = await session.execute(
        scoped(select(UsageRecord))
        .order_by(UsageRecord.created_at.desc(), UsageRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return UsagePage(
        count=count, results=[UsageRecordOut.model_validate(r) for r in rows.scalars()]
    )


def _bucket_columns() -> list[Any]:
    provider_cost = case(
        (UsageRecord.cost_basis == "provider_price", UsageRecord.cost_usd), else_=Decimal(0)
    )
    estimated_cost = case(
        (UsageRecord.cost_basis == "operational_estimate", UsageRecord.cost_usd), else_=Decimal(0)
    )
    return [
        func.count().label("requests"),
        func.count().filter(UsageRecord.status == "error").label("errors"),
        func.coalesce(func.sum(UsageRecord.input_tokens), 0).label("input_tokens"),
        func.coalesce(func.sum(UsageRecord.output_tokens), 0).label("output_tokens"),
        func.coalesce(func.sum(provider_cost), 0).label("cost_usd"),
        func.coalesce(func.sum(estimated_cost), 0).label("estimated_cost_usd"),
        func.avg(UsageRecord.latency_ms)
        .filter(UsageRecord.status == "success")
        .label("avg_latency_ms"),
    ]


def _bucket(key: str, row: Any) -> UsageBucket:
    return UsageBucket(
        key=key,
        requests=row.requests,
        errors=row.errors,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        cost_usd=row.cost_usd,
        estimated_cost_usd=row.estimated_cost_usd,
        avg_latency_ms=round(float(row.avg_latency_ms), 1)
        if row.avg_latency_ms is not None
        else None,
    )


@router.get(_USAGE + "/summary", response_model=UsageSummary)
async def usage_summary(
    organization_id: uuid.UUID,
    auth: CanReadUsage,
    session: Session,
    days: int = Query(default=30, ge=1, le=365),
    workspace_id: uuid.UUID | None = None,
) -> UsageSummary:
    since = datetime.now(UTC) - timedelta(days=days)
    base = {"workspace_id": workspace_id}
    totals = (
        await session.execute(
            _filtered(select(*_bucket_columns()), organization_id, **base).where(
                UsageRecord.created_at >= since
            )
        )
    ).one()
    model_key = func.coalesce(UsageRecord.model_alias, "(none)")
    by_model = await session.execute(
        _filtered(select(model_key.label("key"), *_bucket_columns()), organization_id, **base)
        .where(UsageRecord.created_at >= since)
        .group_by(model_key)
        .order_by(func.count().desc())
    )
    # UTC calendar days, whatever the time zone of the database session.
    day = func.date_trunc("day", func.timezone("UTC", UsageRecord.created_at))
    by_day = await session.execute(
        _filtered(select(day.label("key"), *_bucket_columns()), organization_id, **base)
        .where(UsageRecord.created_at >= since)
        .group_by(day)
        .order_by(day)
    )
    return UsageSummary(
        since=since,
        totals=_bucket("total", totals),
        by_model=[_bucket(str(row.key), row) for row in by_model],
        by_day=[_bucket(row.key.date().isoformat(), row) for row in by_day],
    )
