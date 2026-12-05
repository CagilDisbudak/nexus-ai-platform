"""Budget reservations on real PostgreSQL: limits, settlement, release, concurrency, stale sweeping."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from nexus_gateway import budgets
from nexus_gateway.models import Budget, BudgetPeriod, BudgetReservation
from nexus_gateway.service import GatewayState

pytestmark = pytest.mark.anyio


async def _budget(
    state: GatewayState, organization_id: uuid.UUID, limit: str, *, user_id: uuid.UUID | None = None
) -> Budget:
    async with state.sessions() as session, session.begin():
        budget = Budget(
            organization_id=organization_id,
            scope="user" if user_id else "organization",
            user_id=user_id,
            period="monthly",
            limit_usd=Decimal(limit),
        )
        session.add(budget)
    return budget


async def _period(state: GatewayState, budget: Budget) -> BudgetPeriod:
    async with state.sessions() as session:
        return (
            await session.execute(select(BudgetPeriod).where(BudgetPeriod.budget_id == budget.id))
        ).scalar_one()


async def _reserve(
    state: GatewayState, organization_id: uuid.UUID, user_id: uuid.UUID, amount: str
) -> uuid.UUID:
    request_id = uuid.uuid4()
    async with state.sessions() as session, session.begin():
        await budgets.reserve(
            session,
            organization_id=organization_id,
            user_id=user_id,
            request_id=request_id,
            amount=Decimal(amount),
        )
    return request_id


async def test_reserve_settle_release_accounting(state: GatewayState) -> None:
    organization_id, user_id = uuid.uuid4(), uuid.uuid4()
    budget = await _budget(state, organization_id, "1.00")
    first = await _reserve(state, organization_id, user_id, "0.40")
    second = await _reserve(state, organization_id, user_id, "0.40")
    period = await _period(state, budget)
    assert period.reserved_usd == Decimal("0.80")

    async with state.sessions() as session, session.begin():
        await budgets.settle(session, request_id=first, actual=Decimal("0.10"))
        await budgets.release(session, request_id=second)
    period = await _period(state, budget)
    assert period.reserved_usd == 0
    assert period.spent_usd == Decimal("0.10")
    async with state.sessions() as session:
        statuses = sorted((await session.execute(select(BudgetReservation.status))).scalars())
    assert statuses == ["released", "settled"]


async def test_exceeding_any_applicable_budget_rejects_before_reserving(
    state: GatewayState,
) -> None:
    organization_id, user_id = uuid.uuid4(), uuid.uuid4()
    org_budget = await _budget(state, organization_id, "5.00")
    await _budget(state, organization_id, "0.50", user_id=user_id)
    with pytest.raises(budgets.BudgetExceededError) as error:
        await _reserve(state, organization_id, user_id, "0.60")
    assert error.value.status == 402
    assert error.value.extra["budget_scope"] == "user"
    # The rejected transaction rolled back entirely, including the lazily created period rows.
    async with state.sessions() as session:
        status = await budgets.budget_status(session, org_budget)
    assert status.reserved_usd == 0
    assert status.remaining_usd == Decimal("5.00")
    # Another user is only bound by the organization budget.
    await _reserve(state, organization_id, uuid.uuid4(), "0.60")


async def test_free_requests_and_unbudgeted_organizations_reserve_nothing(
    state: GatewayState,
) -> None:
    organization_id = uuid.uuid4()
    await _reserve(state, organization_id, uuid.uuid4(), "1000")
    await _budget(state, organization_id, "1.00")
    await _reserve(state, organization_id, uuid.uuid4(), "0")
    async with state.sessions() as session:
        assert (await session.execute(select(BudgetReservation))).first() is None


async def test_concurrent_reservations_never_overspend(state: GatewayState) -> None:
    """Twenty concurrent requests of 0.10 against a 1.00 budget: exactly ten may reserve."""
    organization_id = uuid.uuid4()
    budget = await _budget(state, organization_id, "1.00")

    async def attempt() -> bool:
        try:
            await _reserve(state, organization_id, uuid.uuid4(), "0.10")
        except budgets.BudgetExceededError:
            return False
        return True

    outcomes = await asyncio.gather(*(attempt() for _ in range(20)))
    assert outcomes.count(True) == 10
    period = await _period(state, budget)
    assert period.reserved_usd == Decimal("1.00")
    assert period.reserved_usd + period.spent_usd <= budget.limit_usd


async def test_stale_reservations_are_released_by_the_sweeper(state: GatewayState) -> None:
    organization_id, user_id = uuid.uuid4(), uuid.uuid4()
    budget = await _budget(state, organization_id, "1.00")
    request_id = await _reserve(state, organization_id, user_id, "0.75")
    async with state.sessions() as session, session.begin():
        await session.execute(
            update(BudgetReservation)
            .where(BudgetReservation.request_id == request_id)
            .values(created_at=datetime.now(UTC) - timedelta(hours=1))
        )
    async with state.sessions() as session, session.begin():
        released = await budgets.sweep_stale_reservations(session, older_than=timedelta(minutes=15))
    assert released == 1
    assert (await _period(state, budget)).reserved_usd == 0


def test_period_boundaries() -> None:
    now = datetime(2026, 12, 5, 21, 30, tzinfo=UTC)
    assert budgets.period_start("daily", now) == datetime(2026, 12, 5, tzinfo=UTC)
    assert budgets.period_start("monthly", now) == datetime(2026, 12, 1, tzinfo=UTC)
    assert budgets.period_start("total", now).year == 1970
