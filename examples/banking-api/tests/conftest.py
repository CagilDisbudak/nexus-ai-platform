import pytest
from rest_framework.test import APIClient

from accounts.models import Account, Customer
from tests.factories import make_account


@pytest.fixture
def customer(db: None) -> Customer:
    return Customer.objects.create(name="Test Orchard Supplies", email="owner@orchard.example.com")


@pytest.fixture
def other_customer(db: None) -> Customer:
    return Customer.objects.create(name="Test Granite Works", email="owner@granite.example.com")


@pytest.fixture
def account(customer: Customer) -> Account:
    return make_account(customer, "XX00TEST0000000001", balance="5000.00")


@pytest.fixture
def other_account(other_customer: Customer) -> Account:
    return make_account(other_customer, "XX00TEST0000000099", balance="900.00")


@pytest.fixture
def client_for():
    """Return an API client that acts for the given customer through X-Customer-Id."""

    def build(customer: Customer) -> APIClient:
        client = APIClient()
        client.credentials(HTTP_X_CUSTOMER_ID=str(customer.pk))
        return client

    return build
