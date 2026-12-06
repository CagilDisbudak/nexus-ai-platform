"""Budget reservations with pessimistic locking (LLM-007, DIST-008, ADR-0017).

Before a provider call, the estimated maximum cost is reserved against every applicable budget (the
organization's and the user's) inside one transaction that locks the budgets' current-period rows in a fixed
order. Concurrent requests therefore serialize per budget and can never overspend the limit with reserved
amounts. After the call the reservation is settled with the actual cost or released on failure; a sweeper
releases reservations orphaned by crashes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_gateway.errors import ProblemError
from nexus_gateway.models import Budget, BudgetPeriod, BudgetReservation, ModelDeployment

_QUANTUM = Decimal("0.00000001")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def quantize(amount: Decimal) -> Decimal:
    return amount.quantize(_QUANTUM)


def cost_of(model: ModelDeployment, input_tokens: int, output_tokens: int) -> Decimal:
    total = (
        Decimal(input_tokens) * model.input_cost_per_million
        + Decimal(output_tokens) * model.output_cost_per_million
    ) / Decimal(1_000_000)
    return quantize(total)


def period_start(period: str, now: datetime) -> datetime:
    if period == "daily":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "monthly":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return _EPOCH


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    period_start: datetime
    spent_usd: Decimal
    reserved_usd: Decimal
    limit_usd: Decimal

    @property
    def remaining_usd(self) -> Decimal:
        return max(Decimal(0), self.limit_usd - self.spent_usd - self.reserved_usd)


class BudgetExceededError(ProblemError):
    def __init__(self, budget: Budget, available: Decimal, required: Decimal) -> None:
        super().__init__(
            402,
            "budget_exceeded",
            f"The {budget.period} {budget.scope} budget does not cover this request "
            f"(available {available:.6f} USD, estimated {required:.6f} USD).",
            extra={
                "budget_id": str(budget.id),
                "budget_scope": budget.scope,
                "available_usd": f"{available:.8f}",
                "estimated_usd": f"{required:.8f}",
            },
        )
        # Plain values only: the ORM instance expires when the rejecting transaction rolls back.
        self.budget_id = budget.id
        self.budget_scope = budget.scope


async def _current_periods(
    session: AsyncSession, budgets: list[Budget], now: datetime, *, lock: bool
) -> dict[uuid.UUID, BudgetPeriod]:
    starts = {budget.id: period_start(budget.period, now) for budget in budgets}
    if not starts:
        return {}
    await session.execute(
        insert(BudgetPeriod)
        .values(
            [
                {"id": uuid.uuid4(), "budget_id": bid, "period_start": start}
                for bid, start in starts.items()
            ]
        )
        .on_conflict_do_nothing(index_elements=["budget_id", "period_start"])
    )
    query = (
        select(BudgetPeriod)
        .where(
            or_(
                *[
                    (BudgetPeriod.budget_id == bid) & (BudgetPeriod.period_start == start)
                    for bid, start in starts.items()
                ]
            )
        )
        .order_by(BudgetPeriod.budget_id)  # fixed lock order prevents deadlocks
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    rows = (await session.execute(query)).scalars().all()
    return {row.budget_id: row for row in rows}


async def applicable_budgets(
    session: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID
) -> list[Budget]:
    rows = await session.execute(
        select(Budget)
        .where(
            Budget.organization_id == organization_id,
            Budget.enabled.is_(True),
            or_(
                Budget.scope == "organization",
                (Budget.scope == "user") & (Budget.user_id == user_id),
            ),
        )
        .order_by(Budget.id)
    )
    return list(rows.scalars().all())


async def reserve(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    request_id: uuid.UUID,
    amount: Decimal,
    now: datetime | None = None,
) -> int:
    """Reserve ``amount`` against all applicable budgets or raise ``BudgetExceededError``.

    Must run inside a transaction; returns the number of reservations created.
    """
    amount = quantize(amount)
    budgets = await applicable_budgets(session, organization_id, user_id)
    if not budgets or amount <= 0:
        return 0
    periods = await _current_periods(session, budgets, now or datetime.now(UTC), lock=True)
    for budget in budgets:
        period = periods[budget.id]
        available = budget.limit_usd - period.spent_usd - period.reserved_usd
        if amount > available:
            raise BudgetExceededError(budget, max(Decimal(0), available), amount)
    for budget in budgets:
        period = periods[budget.id]
        period.reserved_usd = quantize(period.reserved_usd + amount)
        session.add(
            BudgetReservation(request_id=request_id, budget_period_id=period.id, amount_usd=amount)
        )
    return len(budgets)


async def _resolve(session: AsyncSession, request_id: uuid.UUID, actual: Decimal | None) -> None:
    reservations = (
        (
            await session.execute(
                select(BudgetReservation)
                .where(
                    BudgetReservation.request_id == request_id,
                    BudgetReservation.status == "reserved",
                )
                .order_by(BudgetReservation.budget_period_id)
            )
        )
        .scalars()
        .all()
    )
    if not reservations:
        return
    period_ids = sorted({r.budget_period_id for r in reservations})
    periods = {
        p.id: p
        for p in (
            await session.execute(
                select(BudgetPeriod)
                .where(BudgetPeriod.id.in_(period_ids))
                .order_by(BudgetPeriod.budget_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    now = datetime.now(UTC)
    for reservation in reservations:
        period = periods[reservation.budget_period_id]
        period.reserved_usd = quantize(
            max(Decimal(0), period.reserved_usd - reservation.amount_usd)
        )
        if actual is not None:
            period.spent_usd = quantize(period.spent_usd + actual)
            reservation.status = "settled"
            reservation.actual_usd = quantize(actual)
        else:
            reservation.status = "released"
        reservation.resolved_at = now


async def settle(session: AsyncSession, *, request_id: uuid.UUID, actual: Decimal) -> None:
    await _resolve(session, request_id, quantize(actual))


async def release(session: AsyncSession, *, request_id: uuid.UUID) -> None:
    await _resolve(session, request_id, None)


async def sweep_stale_reservations(session: AsyncSession, *, older_than: timedelta) -> int:
    """Release reservations left open by crashed requests (compensation)."""
    cutoff = datetime.now(UTC) - older_than
    request_ids = (
        (
            await session.execute(
                select(BudgetReservation.request_id)
                .where(
                    BudgetReservation.status == "reserved", BudgetReservation.created_at < cutoff
                )
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    for request_id in request_ids:
        await release(session, request_id=request_id)
    return len(request_ids)


async def budget_status(session: AsyncSession, budget: Budget) -> BudgetStatus:
    start = period_start(budget.period, datetime.now(UTC))
    period = (
        await session.execute(
            select(BudgetPeriod).where(
                BudgetPeriod.budget_id == budget.id, BudgetPeriod.period_start == start
            )
        )
    ).scalar_one_or_none()
    spent = period.spent_usd if period else Decimal(0)
    reserved = period.reserved_usd if period else Decimal(0)
    return BudgetStatus(start, spent, reserved, budget.limit_usd)
