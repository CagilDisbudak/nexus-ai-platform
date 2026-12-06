"""HTTP API for accounts. Business rules live in accounts.services."""

from typing import Any

from django.db.models import QuerySet
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import exception_handler

from accounts import services
from accounts.models import Account
from accounts.serializers import (
    AccountSerializer,
    DailyLimitSerializer,
    TransactionCreateSerializer,
    TransactionSerializer,
)


class AccountViewSet(viewsets.ReadOnlyModelViewSet):
    """Accounts of the calling customer.

    The queryset is always scoped to the customer from ``X-Customer-Id``, so another
    customer's account is indistinguishable from a missing one (HTTP 404).
    """

    serializer_class = AccountSerializer

    def get_queryset(self) -> QuerySet[Account]:
        return Account.objects.filter(customer=self.request.user)

    @action(detail=True, methods=["get", "post"])
    def transactions(self, request: Request, pk: str | None = None) -> Response:
        account = self.get_object()
        if request.method == "POST":
            payload = TransactionCreateSerializer(data=request.data)
            payload.is_valid(raise_exception=True)
            entry = services.post_transaction(
                account=account,
                actor=f"customer:{request.user.pk}",
                **payload.validated_data,
            )
            return Response(TransactionSerializer(entry).data, status=status.HTTP_201_CREATED)

        page = self.paginate_queryset(account.transactions.all())
        return self.get_paginated_response(TransactionSerializer(page, many=True).data)

    @action(detail=True, methods=["get"], url_path="daily-limit")
    def daily_limit(self, request: Request, pk: str | None = None) -> Response:
        account = self.get_object()
        return Response(DailyLimitSerializer(services.daily_limit_status(account)).data)


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """Map domain errors to HTTP 400 ``{"code", "detail"}``; defer everything else to DRF."""
    if isinstance(exc, services.DomainError):
        return Response(
            {"code": exc.code, "detail": exc.message}, status=status.HTTP_400_BAD_REQUEST
        )
    return exception_handler(exc, context)
