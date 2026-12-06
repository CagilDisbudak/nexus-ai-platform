from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.models import Account, Customer, Transaction


@pytest.mark.django_db
@pytest.mark.parametrize("email", ["finance@lantern.test", "finance@example.com.evil.test"])
def test_customer_email_must_use_example_domain(email: str) -> None:
    with pytest.raises(ValidationError, match=r"example\.com"):
        Customer(name="Test Lantern Labs", email=email).full_clean()


@pytest.mark.django_db
@pytest.mark.parametrize("email", ["finance@example.com", "finance@lantern.example.com"])
def test_customer_email_accepts_example_domains(email: str) -> None:
    Customer(name="Test Lantern Labs", email=email).full_clean()


@pytest.mark.parametrize("number", ["DE89370400440532013000", "XX1", "xx00test00000001"])
def test_account_number_must_be_synthetic(customer: Customer, number: str) -> None:
    account = Account(customer=customer, number=number)
    with pytest.raises(ValidationError):
        account.full_clean()


def test_account_defaults(customer: Customer) -> None:
    account = Account.objects.create(customer=customer, number="XX00TEST0000000002")

    assert account.currency == "EUR"
    assert account.balance == Decimal("0.00")
    assert account.daily_limit == Decimal("1500.00")
    assert account.is_business is False
    assert str(account) == "XX00TEST0000000002 (EUR)"


def test_database_rejects_non_positive_transaction_amount(account: Account) -> None:
    with pytest.raises(IntegrityError), transaction.atomic():
        Transaction.objects.create(account=account, kind=Transaction.Kind.CREDIT, amount=0)


def test_database_rejects_negative_balance(account: Account) -> None:
    account.balance = Decimal("-0.01")
    with pytest.raises(IntegrityError), transaction.atomic():
        account.save()


def test_transactions_are_listed_newest_first(account: Account) -> None:
    older = Transaction.objects.create(account=account, kind="credit", amount=Decimal("1.00"))
    newer = Transaction.objects.create(account=account, kind="credit", amount=Decimal("2.00"))

    assert list(account.transactions.filter(pk__in=[older.pk, newer.pk])) == [newer, older]
