"""URL configuration. Paths intentionally have no trailing slashes (APPEND_SLASH is disabled)."""

from __future__ import annotations

from django.urls import URLPattern, URLResolver, include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from nexus_control.accounts import views as accounts
from nexus_control.approvals import views as approvals
from nexus_control.audit import views as audit
from nexus_control.common import health, metrics
from nexus_control.config import get_settings
from nexus_control.iam import views as iam
from nexus_control.tenancy import views as tenancy
from nexus_control.workflows import views as workflows

auth_patterns = [
    path("register", accounts.RegisterView.as_view(), name="auth-register"),
    path("login", accounts.LoginView.as_view(), name="auth-login"),
    path("refresh", accounts.RefreshView.as_view(), name="auth-refresh"),
    path("logout", accounts.LogoutView.as_view(), name="auth-logout"),
]

user_patterns = [
    path("me", accounts.MeView.as_view(), name="users-me"),
    path("me/password", accounts.ChangePasswordView.as_view(), name="users-me-password"),
    path("me/sessions", accounts.SessionListView.as_view(), name="users-me-sessions"),
    path(
        "me/sessions/<uuid:session_id>",
        accounts.SessionDetailView.as_view(),
        name="users-me-session",
    ),
]

organization_patterns = [
    path("<uuid:organization_id>", tenancy.OrganizationDetailView.as_view(), name="organization"),
    path("<uuid:organization_id>/members", tenancy.MemberListCreateView.as_view(), name="members"),
    path(
        "<uuid:organization_id>/members/<uuid:membership_id>",
        tenancy.MemberDetailView.as_view(),
        name="member",
    ),
    path(
        "<uuid:organization_id>/role-assignments",
        tenancy.RoleAssignmentListCreateView.as_view(),
        name="role-assignments",
    ),
    path(
        "<uuid:organization_id>/role-assignments/<uuid:assignment_id>",
        tenancy.RoleAssignmentDetailView.as_view(),
        name="role-assignment",
    ),
    path(
        "<uuid:organization_id>/workspaces",
        tenancy.WorkspaceListCreateView.as_view(),
        name="workspaces",
    ),
    path("<uuid:organization_id>/api-keys", iam.APIKeyListCreateView.as_view(), name="api-keys"),
    path(
        "<uuid:organization_id>/api-keys/<uuid:key_id>",
        iam.APIKeyDetailView.as_view(),
        name="api-key",
    ),
    path(
        "<uuid:organization_id>/audit-events",
        audit.AuditEventListView.as_view(),
        name="audit-events",
    ),
    path(
        "<uuid:organization_id>/invitations",
        tenancy.InvitationListCreateView.as_view(),
        name="invitations",
    ),
    path(
        "<uuid:organization_id>/invitations/<uuid:invitation_id>/revoke",
        tenancy.InvitationRevokeView.as_view(),
        name="invitation-revoke",
    ),
    path(
        "<uuid:organization_id>/service-accounts",
        iam.ServiceAccountListCreateView.as_view(),
        name="service-accounts",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>",
        iam.ServiceAccountDetailView.as_view(),
        name="service-account",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/disable",
        iam.ServiceAccountDisableView.as_view(),
        name="service-account-disable",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/enable",
        iam.ServiceAccountEnableView.as_view(),
        name="service-account-enable",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/role-assignments",
        iam.ServiceAccountRoleAssignmentListCreateView.as_view(),
        name="service-account-role-assignments",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/role-assignments/"
        "<uuid:assignment_id>",
        iam.ServiceAccountRoleAssignmentDetailView.as_view(),
        name="service-account-role-assignment",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/api-keys",
        iam.ServiceAccountAPIKeyListCreateView.as_view(),
        name="service-account-api-keys",
    ),
    path(
        "<uuid:organization_id>/service-accounts/<uuid:service_account_id>/api-keys/<uuid:key_id>",
        iam.ServiceAccountAPIKeyDetailView.as_view(),
        name="service-account-api-key",
    ),
    path(
        "<uuid:organization_id>/approvals", approvals.ApprovalListView.as_view(), name="approvals"
    ),
    path(
        "<uuid:organization_id>/feature-flags",
        workflows.FeatureFlagView.as_view(),
        name="feature-flags",
    ),
    path(
        "<uuid:organization_id>/approvals/<uuid:approval_id>",
        approvals.ApprovalDetailView.as_view(),
        name="approval",
    ),
    path(
        "<uuid:organization_id>/approvals/<uuid:approval_id>/approve",
        approvals.ApprovalApproveView.as_view(),
        name="approval-approve",
    ),
    path(
        "<uuid:organization_id>/approvals/<uuid:approval_id>/reject",
        approvals.ApprovalRejectView.as_view(),
        name="approval-reject",
    ),
    path(
        "<uuid:organization_id>/approvals/<uuid:approval_id>/request-changes",
        approvals.ApprovalRequestChangesView.as_view(),
        name="approval-request-changes",
    ),
    path(
        "<uuid:organization_id>/approvals/<uuid:approval_id>/cancel",
        approvals.ApprovalCancelView.as_view(),
        name="approval-cancel",
    ),
]

api_v1_patterns: list[URLPattern | URLResolver] = [
    path("auth/", include(auth_patterns)),
    path("users/", include(user_patterns)),
    path("organizations", tenancy.OrganizationListCreateView.as_view(), name="organizations"),
    path("organizations/", include(organization_patterns)),
    path("workspaces/<uuid:workspace_id>", tenancy.WorkspaceDetailView.as_view(), name="workspace"),
    path(
        "workspaces/<uuid:workspace_id>/workflows",
        workflows.WorkflowListView.as_view(),
        name="workflows",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/catalog",
        workflows.NodeCatalogView.as_view(),
        name="workflow-catalog",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/validate",
        workflows.WorkflowValidateView.as_view(),
        name="workflow-validate",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/<uuid:workflow_id>",
        workflows.WorkflowDetailView.as_view(),
        name="workflow",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/<uuid:workflow_id>/publish",
        workflows.WorkflowPublishView.as_view(),
        name="workflow-publish",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/<uuid:workflow_id>/versions",
        workflows.WorkflowVersionListView.as_view(),
        name="workflow-versions",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/<uuid:workflow_id>/export",
        workflows.WorkflowExportView.as_view(),
        name="workflow-export",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflows/<uuid:workflow_id>/runs",
        workflows.WorkflowRunListView.as_view(),
        name="workflow-runs",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflow-runs/<uuid:run_id>",
        workflows.WorkflowRunDetailView.as_view(),
        name="workflow-run",
    ),
    path(
        "workspaces/<uuid:workspace_id>/workflow-runs/<uuid:run_id>/<str:action>",
        workflows.WorkflowRunActionView.as_view(),
        name="workflow-run-action",
    ),
    path("invitations/<str:token>", tenancy.InvitationPreviewView.as_view(), name="invitation"),
    path(
        "invitations/<str:token>/accept",
        tenancy.InvitationAcceptView.as_view(),
        name="invitation-accept",
    ),
    path("roles", iam.RoleListView.as_view(), name="roles"),
    path("permissions", iam.PermissionListView.as_view(), name="permissions"),
    path(
        "platform/organizations",
        iam.PlatformOrganizationListView.as_view(),
        name="platform-organizations",
    ),
    path("system/health", health.SystemHealthView.as_view(), name="system-health"),
]

if get_settings().api_docs_enabled:
    api_v1_patterns += [
        path("schema", SpectacularAPIView.as_view(), name="schema"),
        path("docs", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    ]

urlpatterns = [
    path("health/live", health.liveness, name="health-live"),
    path("metrics", metrics.metrics_view, name="metrics"),
    path("health/ready", health.readiness, name="health-ready"),
    path(".well-known/jwks.json", accounts.jwks, name="jwks"),
    path("api/v1/", include(api_v1_patterns)),
    path("internal/v1/", include("nexus_control.internal.urls")),
]
