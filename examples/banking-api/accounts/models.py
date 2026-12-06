"""Data model of the synthetic bank: customers, their accounts, transactions, and audit events."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

PERSONAL_DEFAULT_DAILY_LIMIT = Decimal("1500.00")
BUSINESS_DEFAULT_DAILY_LIMIT = Decimal("5000.00")

# Synthetic IBAN-like numbers use the country code "XX", which no real IBAN uses.
validate_account_number = RegexValidator(
    regex=r"^XX\d{2}[A-Z0-9]{8,30}$",
    message="Account numbers are synthetic: 'XX', two digits, then 8-30 letters or digits.",
)


def validate_example_email(value: str) -> None:
    """Only the reserved example.com domain (RFC 2606) and its subdomains are allowed."""
    domain = value.rpartition("@")[2].lower()
    if domain != "example.com" and not domain.endswith(".example.com"):
        raise ValidationError("Customer emails must use the example.com domain.")


class Customer(models.Model):
    name = models.CharField(max_length=120)
    email = models.EmailField(unique=True, validators=[validate_example_email])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.name


class Account(models.Model):
    class Currency(models.TextChoices):
        EUR = "EUR", "Euro"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="accounts")
    number = models.CharField(max_length=34, unique=True, validators=[validate_account_number])
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.EUR)
    balance = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    daily_limit = models.DecimalField(
        max_digits=10, decimal_places=2, default=PERSONAL_DEFAULT_DAILY_LIMIT
    )
    is_business = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(balance__gte=0), name="account_balance_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(daily_limit__gt=0), name="account_daily_limit_positive"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.number} ({self.currency})"


class Transaction(models.Model):
    class Kind(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Credit"

    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="transactions")
    kind = models.CharField(max_length=6, choices=Kind.choices)
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    description = models.CharField(max_length=140, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="transaction_amount_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount} on {self.account.number}"


class AuditEvent(models.Model):
    """Append-only record of a state change, written in the same database transaction."""

    actor = models.CharField(max_length=64)
    action = models.CharField(max_length=64)
    account = models.ForeignKey(
        Account, on_delete=models.PROTECT, related_name="audit_events", null=True, blank=True
    )
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.action} by {self.actor}"
