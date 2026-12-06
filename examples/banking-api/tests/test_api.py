from collections.abc import Callable
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from accounts.models import Account, Customer, Transaction
from tests.factories import make_account

ClientFor = Callable[[Customer], APIClient]


# --- Caller identification -------------------------------------------------------------------


@pytest.mark.django_db
def test_missing_customer_header_is_unauthorized() -> None:
    response = APIClient().get("/api/accounts/")

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "X-Customer-Id"


@pytest.mark.django_db
@pytest.mark.parametrize("header", ["abc", "0", "-1", "12345678901234567890", "999999"])
def test_invalid_or_unknown_customer_header_is_unauthorized(header: str) -> None:
    client = APIClient()
    client.credentials(HTTP_X_CUSTOMER_ID=header)

    assert client.get("/api/accounts/").status_code == 401


# --- Ownership (mirrors tenant isolation) ----------------------------------------------------


def test_list_returns_only_the_callers_accounts(
    client_for: ClientFor, account: Account, other_account: Account
) -> None:
    response = client_for(account.customer).get("/api/accounts/")

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert [item["number"] for item in response.json()["results"]] == [account.number]


@pytest.mark.parametrize("suffix", ["", "transactions/", "daily-limit/"])
def test_other_customers_account_is_not_found(
    client_for: ClientFor, customer: Customer, other_account: Account, suffix: str
) -> None:
    response = client_for(customer).get(f"/api/accounts/{other_account.pk}/{suffix}")

    assert response.status_code == 404


def test_cannot_post_a_transaction_on_another_customers_account(
    client_for: ClientFor, customer: Customer, other_account: Account
) -> None:
    response = client_for(customer).post(
        f"/api/accounts/{other_account.pk}/transactions/",
        {"kind": "debit", "amount": "10.00"},
        format="json",
    )

    assert response.status_code == 404
    other_account.refresh_from_db()
    assert other_account.balance == Decimal("900.00")
    assert not other_account.transactions.filter(kind=Transaction.Kind.DEBIT).exists()


# --- Accounts and transactions -------------------------------------------------------------


def test_retrieve_account(client_for: ClientFor, account: Account) -> None:
    response = client_for(account.customer).get(f"/api/accounts/{account.pk}/")

    assert response.status_code == 200
    assert response.json() == {
        "id": account.pk,
        "number": "XX00TEST0000000001",
        "currency": "EUR",
        "balance": "5000.00",
        "daily_limit": "1500.00",
        "is_business": False,
        "created_at": response.json()["created_at"],
    }


def test_list_transactions(client_for: ClientFor, account: Account) -> None:
    response = client_for(account.customer).get(f"/api/accounts/{account.pk}/transactions/")

    assert response.status_code == 200
    results = response.json()["results"]
    assert [(item["kind"], item["amount"]) for item in results] == [("credit", "5000.00")]


def test_post_debit(client_for: ClientFor, account: Account) -> None:
    response = client_for(account.customer).post(
        f"/api/accounts/{account.pk}/transactions/",
        {"kind": "debit", "amount": "250.00", "description": "Office supplies"},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["amount"] == "250.00"
    assert response.json()["description"] == "Office supplies"
    account.refresh_from_db()
    assert account.balance == Decimal("4750.00")


def test_post_credit_without_description(client_for: ClientFor, account: Account) -> None:
    response = client_for(account.customer).post(
        f"/api/accounts/{account.pk}/transactions/",
        {"kind": "credit", "amount": "99.99"},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["description"] == ""


def test_debit_over_daily_limit_returns_domain_error(
    client_for: ClientFor, account: Account
) -> None:
    response = client_for(account.customer).post(
        f"/api/accounts/{account.pk}/transactions/",
        {"kind": "debit", "amount": "1500.01"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["code"] == "daily_limit_exceeded"
    assert "1500.00" in response.json()["detail"]


def test_debit_over_balance_returns_domain_error(client_for: ClientFor, customer: Customer) -> None:
    small = make_account(customer, "XX00TEST0000000020", balance="40.00")

    response = client_for(customer).post(
        f"/api/accounts/{small.pk}/transactions/",
        {"kind": "debit", "amount": "40.01"},
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["code"] == "insufficient_funds"


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "debit", "amount": "0.00"},
        {"kind": "debit", "amount": "-10.00"},
        {"kind": "debit", "amount": "1.001"},
        {"kind": "debit", "amount": "not-a-number"},
        {"kind": "refund", "amount": "10.00"},
        {"amount": "10.00"},
    ],
)
def test_invalid_transaction_payload_is_rejected(
    client_for: ClientFor, account: Account, payload: dict[str, str]
) -> None:
    response = client_for(account.customer).post(
        f"/api/accounts/{account.pk}/transactions/", payload, format="json"
    )

    assert response.status_code == 400
    assert account.transactions.count() == 1


# --- Daily limit (read-only) ---------------------------------------------------------------


def test_daily_limit_status(client_for: ClientFor, account: Account) -> None:
    client = client_for(account.customer)
    client.post(
        f"/api/accounts/{account.pk}/transactions/",
        {"kind": "debit", "amount": "400.50"},
        format="json",
    )

    response = client.get(f"/api/accounts/{account.pk}/daily-limit/")

    assert response.status_code == 200
    assert response.json() == {
        "daily_limit": "1500.00",
        "used_today": "400.50",
        "remaining": "1099.50",
    }


def test_daily_limit_status_for_business_account(client_for: ClientFor, customer: Customer) -> None:
    business = make_account(customer, "XX00TEST0000000021", is_business=True)

    response = client_for(customer).get(f"/api/accounts/{business.pk}/daily-limit/")

    assert response.json() == {
        "daily_limit": "5000.00",
        "used_today": "0.00",
        "remaining": "5000.00",
    }
