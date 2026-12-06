"""Read queries for tenancy resources (N+1-free)."""

from __future__ import annotations

from django.db.models import Count, Prefetch, Q, QuerySet
from django.utils import timezone

from nexus_control.accounts.models import User
from nexus_control.iam.models import RoleAssignment, ServiceAccount
from nexus_control.tenancy.models import Invitation, Organization, OrganizationMembership


def _held_by(principal: User | ServiceAccount) -> Q:
    if isinstance(principal, ServiceAccount):
        return Q(service_account=principal)
    return Q(user=principal)


def organizations_for_service_account(service_account: ServiceAccount) -> QuerySet[Organization]:
    """A service account belongs to exactly one organization."""
    return Organization.objects.filter(
        pk=service_account.organization_id, status=Organization.Status.ACTIVE
    ).prefetch_related(
        Prefetch(
            "role_assignments",
            queryset=RoleAssignment.objects.filter(service_account=service_account).select_related(
                "role"
            ),
            to_attr="my_assignments",
        )
    )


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


def organization_with_counts(
    organization: Organization, principal: User | ServiceAccount
) -> Organization:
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
                queryset=RoleAssignment.objects.filter(_held_by(principal)).select_related("role"),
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


def invitations_of(organization: Organization) -> QuerySet[Invitation]:
    return (
        Invitation.objects.filter(organization=organization)
        .select_related("organization", "created_by", "accepted_by")
        .order_by("-created_at", "-id")
    )


def with_invitation_status(queryset: QuerySet[Invitation], wanted: str) -> QuerySet[Invitation]:
    now = timezone.now()
    if wanted == Invitation.Status.REVOKED:
        return queryset.filter(revoked_at__isnull=False)
    if wanted == Invitation.Status.ACCEPTED:
        return queryset.filter(accepted_at__isnull=False)
    pending = queryset.filter(revoked_at__isnull=True, accepted_at__isnull=True)
    if wanted == Invitation.Status.EXPIRED:
        return pending.filter(expires_at__lte=now)
    return pending.filter(expires_at__gt=now)
