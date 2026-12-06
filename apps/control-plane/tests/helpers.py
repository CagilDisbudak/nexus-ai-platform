"""Test helpers shared across modules."""

from __future__ import annotations

from nexus_control.accounts.models import User
from nexus_control.approvals import services as approval_services
from nexus_control.approvals.hashing import action_hash
from nexus_control.approvals.models import ApprovalRequest
from nexus_control.audit.actors import Actor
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


def create_approval(
    organization: Organization,
    workspace: Workspace,
    requester: User,
    *,
    idempotency_key: str = "test",
    expires_in_seconds: int = 3600,
) -> ApprovalRequest:
    """A pending approval request created through the service layer (as the MCP hub would)."""
    action = {
        "organization_id": str(organization.pk),
        "workspace_id": str(workspace.pk),
        "server": "service-desk",
        "tool": "create_ticket",
        "arguments": {"title": "Test ticket"},
    }
    approval, _created = approval_services.request_approval(
        organization=organization,
        workspace=workspace,
        draft=approval_services.ApprovalDraft(
            idempotency_key=idempotency_key,
            action=action,
            action_hash=action_hash(action),
            tool="service-desk/create_ticket",
            target_resource="",
            arguments=action["arguments"],
            expected_effects="Creates a ticket.",
            risk_category="external_write",
            evidence="",
            execution_id=None,
            agent_key=None,
            expires_in_seconds=expires_in_seconds,
        ),
        requester=approval_services.Requester(
            principal=requester, api_key=None, actor=Actor.for_user(requester)
        ),
        service="mcp-hub",
    )
    return approval
