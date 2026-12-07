"""Internal service-to-service routes (never routed by the edge)."""

from django.urls import path

from nexus_control.approvals import internal_views as approvals
from nexus_control.internal import views
from nexus_control.workflows import views as workflows

urlpatterns = [
    path("authorize", views.AuthorizeView.as_view(), name="internal-authorize"),
    path("audit-events", views.AuditIngestView.as_view(), name="internal-audit-events"),
    path("delegations", views.DelegationView.as_view(), name="internal-delegations"),
    path(
        "workflow-runs/<uuid:run_id>",
        workflows.InternalRunView.as_view(),
        name="internal-workflow-run",
    ),
    path(
        "workflow-runs/<uuid:run_id>/delegation",
        workflows.InternalRunDelegationView.as_view(),
        name="internal-workflow-run-delegation",
    ),
    path(
        "workflow-runs/<uuid:run_id>/report",
        workflows.InternalRunReportView.as_view(),
        name="internal-workflow-run-report",
    ),
    path("feature-flags", workflows.InternalFlagView.as_view(), name="internal-feature-flags"),
    path("approvals", approvals.ApprovalCreateView.as_view(), name="internal-approvals"),
    path(
        "approvals/<uuid:approval_id>",
        approvals.ApprovalDetailInternalView.as_view(),
        name="internal-approval",
    ),
    path(
        "approvals/<uuid:approval_id>/consume",
        approvals.ApprovalConsumeView.as_view(),
        name="internal-approval-consume",
    ),
    path(
        "approvals/<uuid:approval_id>/cancel",
        approvals.ApprovalCancelInternalView.as_view(),
        name="internal-approval-cancel",
    ),
]
