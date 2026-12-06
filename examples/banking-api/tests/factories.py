"""Helpers that build synthetic test data through the service layer."""

from decimal import Decimal

from accounts import services
from accounts.models import Account, Customer, Transaction

ACTOR = "test:fixture"


def make_account(
    customer: Customer, number: str, *, is_business: bool = False, balance: str = "0.00"
) -> Account:
    account = services.open_account(
        customer=customer, number=number, is_business=is_business, actor=ACTOR
    )
    if Decimal(balance) > 0:
        services.post_transaction(
            account=account, kind=Transaction.Kind.CREDIT, amount=Decimal(balance), actor=ACTOR
        )
    return account
