"""Delete audit events older than the retention period (the only sanctioned deletion path)."""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import connection, transaction
from django.utils import timezone

from nexus_control.config import get_settings


class Command(BaseCommand):
    help = "Purge audit events older than NEXUS_AUDIT_RETENTION_DAYS (or --days)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--days", type=int, default=None)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        days = options["days"] or get_settings().audit_retention_days
        cutoff = timezone.now() - timedelta(days=days)
        with transaction.atomic(), connection.cursor() as cursor:
            if options["dry_run"]:
                cursor.execute(
                    "SELECT count(*) FROM audit_auditevent WHERE occurred_at < %s", [cutoff]
                )
                self.stdout.write(
                    f"Would delete {cursor.fetchone()[0]} audit events older than {days} days."
                )
                return
            # The immutability trigger only allows DELETE inside a transaction that sets this flag.
            cursor.execute("SET LOCAL nexus.audit_purge = 'on'")
            cursor.execute("DELETE FROM audit_auditevent WHERE occurred_at < %s", [cutoff])
            self.stdout.write(f"Deleted {cursor.rowcount} audit events older than {days} days.")
