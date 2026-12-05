"""Ensure a JWT signing key exists (generates one in development) and print its key ID."""

from typing import Any

from django.core.management.base import BaseCommand

from nexus_control.accounts.keys import get_key_ring


class Command(BaseCommand):
    help = "Load (or, in development, generate) the JWT signing key and print its key ID."

    def handle(self, *args: Any, **options: Any) -> None:
        ring = get_key_ring()
        self.stdout.write(f"JWT signing key ready (kid={ring.current.kid}).")
