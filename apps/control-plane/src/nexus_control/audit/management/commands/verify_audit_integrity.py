"""Recompute audit event integrity hashes and report rows whose content changed."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from nexus_control.audit.integrity import verify
from nexus_control.audit.models import AuditEvent


class Command(BaseCommand):
    help = "Verify the keyed integrity hash of every audit event (optionally for one organization)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--organization", help="Organization ID to restrict the check to.")

    def handle(self, *args: Any, **options: Any) -> None:
        queryset = AuditEvent.objects.order_by("id")
        if options.get("organization"):
            queryset = queryset.filter(organization_id=options["organization"])
        checked = 0
        invalid: list[str] = []
        for event in queryset.iterator(chunk_size=2000):
            checked += 1
            if not verify(event):
                invalid.append(str(event.pk))
        if invalid:
            raise CommandError(
                f"{len(invalid)} of {checked} audit events failed verification: {', '.join(invalid[:20])}"
            )
        self.stdout.write(f"All {checked} audit events verified.")
