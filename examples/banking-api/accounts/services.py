"""Business rules for accounts. Views stay thin and call these functions.

Every state change runs in one database transaction together with its audit event.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import (
    BUSINESS_DEFAULT_DAILY_LIMIT,
    PERSONAL_DEFAULT_DAILY_LIMIT,
    Account,
    AuditEvent,
    Customer,
    Transaction,
)

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


class DomainError(Exception):
    """A business rule rejected the request. The API maps it to HTTP 400 with ``code``."""

    code = "domain_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidAmountError(DomainError):
    code = "invalid_amount"


class InsufficientFundsError(DomainError):
    code = "insufficient_funds"


class DailyLimitExceededError(DomainError):
    code = "daily_limit_exceeded"


@dataclass(frozen=True)
class DailyLimitStatus:
    daily_limit: Decimal
    used_today: Decimal
    remaining: Decimal


def default_daily_limit(*, is_business: bool) -> Decimal:
    return BUSINESS_DEFAULT_DAILY_LIMIT if is_business else PERSONAL_DEFAULT_DAILY_LIMIT


def record_audit(
    *,
    actor: str,
    action: str,
    account: Account | None = None,
    details: dict[str, str] | None = None,
) -> AuditEvent:
    return AuditEvent.objects.create(
        actor=actor, action=action, account=account, details=details or {}
    )


def open_account(*, customer: Customer, number: str, is_business: bool, actor: str) -> Account:
    """Open an empty EUR account with the default daily limit for its type."""
    with transaction.atomic():
        account = Account(
            customer=customer,
            number=number,
            is_business=is_business,
            daily_limit=default_daily_limit(is_business=is_business),
        )
        account.full_clean()
        account.save()
        record_audit(
            actor=actor,
            action="account.opened",
            account=account,
            details={"daily_limit": str(account.daily_limit)},
        )
    return account


def _business_day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = timezone.make_aware(datetime.combine(timezone.localdate(now), time.min))
    return start, start + timedelta(days=1)


def debits_today(account: Account, *, now: datetime | None = None) -> Decimal:
    """Sum of the account's debits in the current business day (settings.TIME_ZONE)."""
    start, end = _business_day_bounds(now or timezone.now())
    total = Transaction.objects.filter(
        account=account,
        kind=Transaction.Kind.DEBIT,
        created_at__gte=start,
        created_at__lt=end,
    ).aggregate(total=Sum("amount"))["total"]
    return total or ZERO


def daily_limit_status(account: Account, *, now: datetime | None = None) -> DailyLimitStatus:
    used = debits_today(account, now=now)
    return DailyLimitStatus(
        daily_limit=account.daily_limit,
        used_today=used,
        remaining=max(account.daily_limit - used, ZERO),
    )


def post_transaction(
    *,
    account: Account,
    kind: str,
    amount: Decimal,
    description: str = "",
    actor: str,
    now: datetime | None = None,
) -> Transaction:
    """Post a debit or credit and update the balance.

    A debit is rejected when today's debits plus ``amount`` would exceed the daily limit
    (reaching the limit exactly is allowed) or when ``amount`` exceeds the balance.
    """
    if amount <= ZERO or amount != amount.quantize(CENT):
        raise InvalidAmountError("Amount must be positive with at most two decimal places.")
    if kind not in Transaction.Kind.values:
        raise InvalidAmountError(f"Unknown transaction kind '{kind}'.")
    now = now or timezone.now()

    with transaction.atomic():
        # Re-read the account under a row lock so concurrent debits see each other.
        locked = Account.objects.select_for_update().get(pk=account.pk)
        if kind == Transaction.Kind.DEBIT:
            status = daily_limit_status(locked, now=now)
            if amount > status.remaining:
                raise DailyLimitExceededError(
                    f"Debit of {amount} {locked.currency} exceeds the remaining daily limit of "
                    f"{status.remaining} {locked.currency}."
                )
            if amount > locked.balance:
                raise InsufficientFundsError(
                    f"Debit of {amount} {locked.currency} exceeds the balance of "
                    f"{locked.balance} {locked.currency}."
                )
            locked.balance -= amount
        else:
            locked.balance += amount
        locked.save(update_fields=["balance"])

        entry = Transaction.objects.create(
            account=locked, kind=kind, amount=amount, description=description, created_at=now
        )
        record_audit(
            actor=actor,
            action="transaction.posted",
            account=locked,
            details={"transaction_id": str(entry.pk), "kind": kind, "amount": str(amount)},
        )

    account.balance = locked.balance
    return entry
