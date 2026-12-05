"""Grant the Platform Administrator role to an existing user (operator bootstrap)."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from nexus_control.accounts.models import User, normalize_email
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.iam.catalog import PLATFORM_ADMIN
from nexus_control.iam.models import Role, RoleAssignment


class Command(BaseCommand):
    help = "Grant the Platform Administrator role to an existing user."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        user = User.objects.filter(email=normalize_email(options["email"])).first()
        if user is None:
            raise CommandError("No user with that email. Register the account first.")
        role = Role.objects.get(key=PLATFORM_ADMIN, organization__isnull=True)
        with transaction.atomic():
            assignment, created = RoleAssignment.objects.get_or_create(
                scope_type=RoleAssignment.ScopeType.PLATFORM, role=role, user=user
            )
            if created:
                record_event(
                    action="role_assignment.created",
                    actor=Actor.system("create_platform_admin"),
                    resource_type="role_assignment",
                    resource_id=assignment.pk,
                    metadata={"user_id": user.pk, "role": PLATFORM_ADMIN, "scope_type": "platform"},
                )
        self.stdout.write(
            f"{user.email} {'is now' if created else 'already is'} a Platform Administrator."
        )
