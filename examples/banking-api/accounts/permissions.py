from typing import Any

from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from accounts.models import Customer


class IsIdentifiedCustomer(BasePermission):
    """Allow only requests that identified a customer. Object access is scoped in the views."""

    def has_permission(self, request: Request, view: Any) -> bool:
        return isinstance(request.user, Customer)
