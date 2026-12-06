"""Create synthetic demo data. Every name is fictional and every email uses example.com."""

from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts import services
from accounts.models import Account, Customer, Transaction

ACTOR = "system:seed_demo"

# (customer name, email, [(account number, is_business, opening deposit)])
DEMO_CUSTOMERS: list[tuple[str, str, list[tuple[str, bool, Decimal]]]] = [
    (
        "Blue Harbor Logistics Ltd.",
        "treasury@blueharbor.example.com",
        [("XX12NEXUS0000000101", True, Decimal("48250.00"))],
    ),
    (
        "Juniper Ridge Design Studio",
        "finance@juniperridge.example.com",
        [
            ("XX34NEXUS0000000201", True, Decimal("12900.50")),
            ("XX34NEXUS0000000202", False, Decimal("2400.00")),
        ],
    ),
    (
        "Copperleaf Bakery Cooperative",
        "accounts@copperleaf.example.com",
        [("XX56NEXUS0000000301", True, Decimal("7350.25"))],
    ),
    (
        "Demo Household Alpha",
        "household.alpha@example.com",
        [("XX78NEXUS0000000401", False, Decimal("3120.00"))],
    ),
]


class Command(BaseCommand):
    help = "Create synthetic customers and accounts for the NexusAI demo (idempotent)."

    def handle(self, *args: Any, **options: Any) -> None:
        created_accounts = 0
        with transaction.atomic():
            for name, email, accounts in DEMO_CUSTOMERS:
                customer, _ = Customer.objects.get_or_create(email=email, defaults={"name": name})
                for number, is_business, deposit in accounts:
                    if Account.objects.filter(number=number).exists():
                        continue
                    account = services.open_account(
                        customer=customer, number=number, is_business=is_business, actor=ACTOR
                    )
                    services.post_transaction(
                        account=account,
                        kind=Transaction.Kind.CREDIT,
                        amount=deposit,
                        description="Opening deposit (synthetic)",
                        actor=ACTOR,
                    )
                    created_accounts += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Demo data ready: {Customer.objects.count()} customers, "
                f"{Account.objects.count()} accounts ({created_accounts} created now)."
            )
        )
