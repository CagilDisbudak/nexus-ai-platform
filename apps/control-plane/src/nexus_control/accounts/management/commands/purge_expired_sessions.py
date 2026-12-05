"""Delete authentication sessions that expired or were revoked long ago."""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from nexus_control.accounts.services import purge_expired_sessions


class Command(BaseCommand):
    help = "Delete sessions (and their refresh tokens) expired or revoked more than N days ago."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--days", type=int, default=30, help="Retention after expiry/revocation."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        deleted = purge_expired_sessions(older_than=timedelta(days=options["days"]))
        self.stdout.write(f"Deleted {deleted} rows.")
