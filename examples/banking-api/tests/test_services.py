from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from accounts import services
from accounts.models import Account, AuditEvent, Customer, Transaction
from tests.factories import make_account

ACTOR = "test:services"


def debit(account: Account, amount: str, **kwargs: object) -> Transaction:
    return services.post_transaction(
        account=account, kind=Transaction.Kind.DEBIT, amount=Decimal(amount), actor=ACTOR, **kwargs
    )


def test_open_account_uses_default_limit_per_account_type(customer: Customer) -> None:
    personal = make_account(customer, "XX00TEST0000000010")
    business = make_account(customer, "XX00TEST0000000011", is_business=True)

    assert personal.daily_limit == Decimal("1500.00")
    assert business.daily_limit == Decimal("5000.00")
    assert AuditEvent.objects.filter(action="account.opened", account=business).exists()


def test_debit_updates_balance_and_records_audit_event(account: Account) -> None:
    entry = debit(account, "200.00")

    account.refresh_from_db()
    assert account.balance == Decimal("4800.00")
    assert entry.kind == Transaction.Kind.DEBIT
    event = AuditEvent.objects.get(
        action="transaction.posted", details__transaction_id=str(entry.pk)
    )
    assert event.actor == ACTOR
    assert event.details["amount"] == "200.00"


def test_debit_reaching_the_daily_limit_exactly_is_allowed(account: Account) -> None:
    debit(account, "1000.00")
    debit(account, "500.00")

    status = services.daily_limit_status(account)
    assert status.used_today == Decimal("1500.00")
    assert status.remaining == Decimal("0.00")


def test_debit_one_cent_over_the_daily_limit_is_rejected(account: Account) -> None:
    debit(account, "1000.00")

    with pytest.raises(services.DailyLimitExceededError, match=r"remaining daily limit of 500\.00"):
        debit(account, "500.01")

    account.refresh_from_db()
    assert account.balance == Decimal("4000.00")
    assert account.transactions.filter(kind=Transaction.Kind.DEBIT).count() == 1


def test_single_debit_above_the_limit_is_rejected(account: Account) -> None:
    with pytest.raises(services.DailyLimitExceededError) as excinfo:
        debit(account, "1500.01")
    assert excinfo.value.code == "daily_limit_exceeded"


def test_previous_days_debits_do_not_count(account: Account) -> None:
    yesterday = timezone.now() - timedelta(days=1)
    debit(account, "1500.00", now=yesterday)

    debit(account, "1500.00")

    assert services.debits_today(account) == Decimal("1500.00")


def test_credits_do_not_use_the_daily_limit(account: Account) -> None:
    services.post_transaction(
        account=account, kind=Transaction.Kind.CREDIT, amount=Decimal("9000.00"), actor=ACTOR
    )

    assert services.daily_limit_status(account).used_today == Decimal("0.00")


def test_business_account_has_a_higher_limit(customer: Customer) -> None:
    business = make_account(customer, "XX00TEST0000000012", is_business=True, balance="8000.00")

    debit(business, "5000.00")
    with pytest.raises(services.DailyLimitExceededError):
        debit(business, "0.01")


def test_debit_above_balance_is_rejected(customer: Customer) -> None:
    poor = make_account(customer, "XX00TEST0000000013", balance="100.00")

    with pytest.raises(services.InsufficientFundsError) as excinfo:
        debit(poor, "100.01")
    assert excinfo.value.code == "insufficient_funds"

    debit(poor, "100.00")
    poor.refresh_from_db()
    assert poor.balance == Decimal("0.00")


def test_failed_debit_writes_no_transaction_or_audit_event(account: Account) -> None:
    transactions_before = Transaction.objects.count()
    events_before = AuditEvent.objects.count()

    with pytest.raises(services.DailyLimitExceededError):
        debit(account, "2000.00")

    assert Transaction.objects.count() == transactions_before
    assert AuditEvent.objects.count() == events_before


@pytest.mark.parametrize("amount", ["0.00", "-5.00", "10.005"])
def test_invalid_amounts_are_rejected(account: Account, amount: str) -> None:
    with pytest.raises(services.InvalidAmountError):
        debit(account, amount)


def test_remaining_is_never_negative_after_the_limit_is_lowered(account: Account) -> None:
    debit(account, "1200.00")
    Account.objects.filter(pk=account.pk).update(daily_limit=Decimal("1000.00"))
    account.refresh_from_db()

    status = services.daily_limit_status(account)
    assert status.used_today == Decimal("1200.00")
    assert status.remaining == Decimal("0.00")
    with pytest.raises(services.DailyLimitExceededError):
        debit(account, "0.01")
