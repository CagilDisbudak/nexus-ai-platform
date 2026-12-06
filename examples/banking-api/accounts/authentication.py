"""Demo-only caller identification through the ``X-Customer-Id`` header.

This stands in for real authentication (for example OIDC access tokens) so the sample stays
self-contained. The header is trusted as-is, which is acceptable only in this synthetic demo.
"""

import re

from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from accounts.models import Customer

CUSTOMER_HEADER = "X-Customer-Id"
# Positive integer that fits a 64-bit primary key.
_CUSTOMER_ID_PATTERN = re.compile(r"[1-9][0-9]{0,17}")


class CustomerHeaderAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[Customer, None] | None:
        raw = request.headers.get(CUSTOMER_HEADER)
        if raw is None:
            return None
        if not _CUSTOMER_ID_PATTERN.fullmatch(raw):
            raise AuthenticationFailed(f"{CUSTOMER_HEADER} must be a positive integer.")
        customer = Customer.objects.filter(pk=int(raw)).first()
        if customer is None:
            raise AuthenticationFailed("Unknown customer.")
        return customer, None

    def authenticate_header(self, request: Request) -> str:
        # A value here makes DRF answer 401 (not 403) when the header is missing or invalid.
        return CUSTOMER_HEADER
