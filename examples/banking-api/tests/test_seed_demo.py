from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from accounts.models import Account, Customer


@pytest.mark.django_db
def test_seed_demo_creates_synthetic_data_idempotently() -> None:
    call_command("seed_demo", stdout=StringIO())
    call_command("seed_demo", stdout=StringIO())

    assert Customer.objects.count() == 4
    assert Account.objects.count() == 5
    assert all(
        email.endswith("example.com") for email in Customer.objects.values_list("email", flat=True)
    )
    assert all(
        number.startswith("XX") for number in Account.objects.values_list("number", flat=True)
    )
    business = Account.objects.get(number="XX12NEXUS0000000101")
    assert business.is_business
    assert business.daily_limit == Decimal("5000.00")
    assert business.balance == Decimal("48250.00")
    assert business.transactions.count() == 1
