"""Expire pending approval requests past their deadline (reads also expire them lazily)."""

from typing import Any

from django.core.management.base import BaseCommand

from nexus_control.approvals.services import expire_due


class Command(BaseCommand):
    help = "Move every pending approval request past its expiry time to 'expired'."

    def handle(self, *args: Any, **options: Any) -> None:
        expired = expire_due()
        self.stdout.write(f"Expired {expired} approval request(s).")
