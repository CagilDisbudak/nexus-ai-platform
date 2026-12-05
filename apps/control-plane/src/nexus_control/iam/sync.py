"""Synchronize the code-defined permission catalog and system roles into the database."""

from __future__ import annotations

from typing import Any

import structlog
from django.db import transaction

from nexus_control.iam.catalog import PERMISSIONS, ROLES

logger = structlog.get_logger("nexus.iam")


def sync_rbac_catalog(**_: Any) -> None:
    """Idempotently upsert permissions and system roles; removes permissions no longer in the catalog."""
    from nexus_control.iam.models import Permission, Role

    with transaction.atomic():
        known_codes = set()
        for definition in PERMISSIONS:
            Permission.objects.update_or_create(
                code=definition.code,
                defaults={
                    "scope_level": definition.scope_level.value,
                    "category": definition.category,
                    "description": definition.description,
                    "grantable_to_api_keys": definition.grantable_to_api_keys,
                },
            )
            known_codes.add(definition.code)
        removed, _details = Permission.objects.exclude(code__in=known_codes).delete()

        for role_definition in ROLES:
            role, _created = Role.objects.update_or_create(
                organization=None,
                key=role_definition.key,
                defaults={
                    "name": role_definition.name,
                    "description": role_definition.description,
                    "scope_level": role_definition.scope_level.value,
                    "is_system": True,
                },
            )
            role.permissions.set(Permission.objects.filter(code__in=role_definition.permissions))
    logger.info(
        "rbac_catalog_synchronized", permissions=len(known_codes), roles=len(ROLES), removed=removed
    )


def on_post_migrate(sender: Any, **_kwargs: Any) -> None:
    if getattr(sender, "label", None) == "iam":
        sync_rbac_catalog()
