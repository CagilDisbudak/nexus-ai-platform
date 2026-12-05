"""Test helpers shared across modules."""

from __future__ import annotations

from nexus_control.accounts.models import User
from nexus_control.iam.models import RoleAssignment
from nexus_control.tenancy.models import Organization, Workspace

PASSWORD = "correct-horse-battery-staple-42"


def default_workspace(organization: Organization) -> Workspace:
    return Workspace.objects.get(organization=organization, is_default=True)


def assignments_of(user: User, organization: Organization) -> list[tuple[str, str]]:
    return sorted(
        RoleAssignment.objects.filter(user=user, organization=organization).values_list(
            "role__key", "scope_type"
        )
    )
