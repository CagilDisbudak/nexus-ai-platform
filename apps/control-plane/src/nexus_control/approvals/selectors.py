"""Read queries for approval requests (N+1-free: requesters, deciders, and history are preloaded)."""

from __future__ import annotations

from django.db.models import Prefetch, QuerySet

from nexus_control.approvals.models import ApprovalDecision, ApprovalRequest


def approvals() -> QuerySet[ApprovalRequest]:
    return (
        ApprovalRequest.objects.select_related(
            "workspace", "requested_by_user", "requested_by_service_account", "decided_by_user"
        )
        .prefetch_related(
            Prefetch("decisions", queryset=ApprovalDecision.objects.order_by("created_at", "id"))
        )
        .order_by("-created_at", "-id")
    )
