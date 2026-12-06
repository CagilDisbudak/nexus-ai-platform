"""Read queries for service accounts, their role assignments, and their API keys (N+1-free)."""

from __future__ import annotations

import uuid

from django.db.models import Prefetch, QuerySet
from django.db.models.functions import Lower

from nexus_control.iam.models import APIKey, RoleAssignment, ServiceAccount
from nexus_control.tenancy.models import Organization


def service_account_assignments(service_account: ServiceAccount) -> QuerySet[RoleAssignment]:
    return (
        RoleAssignment.objects.filter(
            service_account=service_account, organization_id=service_account.organization_id
        )
        .select_related("role", "workspace")
        .order_by("scope_type", "role__key", "id")
    )


def service_accounts_of(organization: Organization) -> QuerySet[ServiceAccount]:
    return (
        ServiceAccount.objects.filter(organization=organization)
        .select_related("created_by")
        .prefetch_related(
            Prefetch(
                "role_assignments",
                queryset=RoleAssignment.objects.select_related("role", "workspace").order_by(
                    "scope_type", "role__key", "id"
                ),
            )
        )
        .order_by(Lower("name"), "id")
    )


def service_account_in(
    organization: Organization, service_account_id: uuid.UUID
) -> ServiceAccount | None:
    return service_accounts_of(organization).filter(pk=service_account_id).first()


def service_account_keys(service_account: ServiceAccount) -> QuerySet[APIKey]:
    return APIKey.objects.filter(
        service_account=service_account, organization_id=service_account.organization_id
    ).order_by("-created_at", "-id")
