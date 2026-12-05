"""Synchronize the permission catalog and system roles (also runs automatically after migrate)."""

from typing import Any

from django.core.management.base import BaseCommand

from nexus_control.iam.sync import sync_rbac_catalog


class Command(BaseCommand):
    help = "Synchronize permissions and system roles from the code-defined catalog."

    def handle(self, *args: Any, **options: Any) -> None:
        sync_rbac_catalog()
        self.stdout.write("RBAC catalog synchronized.")
