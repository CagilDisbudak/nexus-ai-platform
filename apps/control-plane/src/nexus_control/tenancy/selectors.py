"""Read queries for tenancy resources (N+1-free)."""

from __future__ import annotations

from django.db.models import Count, Prefetch, Q, QuerySet

from nexus_control.accounts.models import User
from nexus_control.iam.models import RoleAssignment
from nexus_control.tenancy.models import Organization, OrganizationMembership


def organizations_for_user(user: User) -> QuerySet[Organization]:
    return (
        Organization.objects.filter(
            memberships__user=user,
            memberships__status=OrganizationMembership.Status.ACTIVE,
            status=Organization.Status.ACTIVE,
        )
        .prefetch_related(
            Prefetch(
                "role_assignments",
                queryset=RoleAssignment.objects.filter(user=user).select_related("role"),
                to_attr="my_assignments",
            )
        )
        .order_by("name", "id")
    )


def organization_with_counts(organization: Organization, user: User) -> Organization:
    return (
        Organization.objects.filter(pk=organization.pk)
        .annotate(
            member_count=Count(
                "memberships",
                filter=Q(memberships__status=OrganizationMembership.Status.ACTIVE),
                distinct=True,
            ),
            workspace_count=Count("workspaces", distinct=True),
        )
        .prefetch_related(
            Prefetch(
                "role_assignments",
                queryset=RoleAssignment.objects.filter(user=user).select_related("role"),
                to_attr="my_assignments",
            )
        )
        .get()
    )


def members_of(
    organization: Organization, search: str | None = None
) -> QuerySet[OrganizationMembership]:
    queryset = (
        OrganizationMembership.objects.filter(organization=organization)
        .select_related("user")
        .prefetch_related(
            Prefetch(
                "user__role_assignments",
                queryset=RoleAssignment.objects.filter(organization=organization)
                .select_related("role", "workspace")
                .order_by("scope_type", "role__key"),
                to_attr="organization_assignments",
            )
        )
        .order_by("user__email")
    )
    if search:
        queryset = queryset.filter(
            Q(user__email__icontains=search) | Q(user__display_name__icontains=search)
        )
    return queryset
