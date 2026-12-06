"""Root URL configuration: the whole API lives under /api/."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("accounts.urls")),
]
