"""Internal service-to-service routes (never routed by the edge)."""

from django.urls import path

from nexus_control.internal import views

urlpatterns = [
    path("authorize", views.AuthorizeView.as_view(), name="internal-authorize"),
    path("audit-events", views.AuditIngestView.as_view(), name="internal-audit-events"),
    path("delegations", views.DelegationView.as_view(), name="internal-delegations"),
]
