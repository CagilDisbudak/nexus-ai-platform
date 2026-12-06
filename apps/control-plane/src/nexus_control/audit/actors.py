"""Who performed an action, independent of the HTTP layer."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from nexus_control.audit.models import ActorType


@dataclass(frozen=True, slots=True)
class Actor:
    type: ActorType
    id: str = ""
    label: str = ""
    # The human accountable for the action (the user, or the owner of a personal API key). ``None`` for
    # service accounts, platform services, and the system.
    user_id: uuid.UUID | None = None

    @classmethod
    def for_user(cls, user: Any) -> Actor:
        return cls(type=ActorType.USER, id=str(user.pk), label=user.email, user_id=user.pk)

    @classmethod
    def for_service(cls, name: str) -> Actor:
        """A platform service acting on its own behalf (authenticated with its service token)."""
        return cls(type=ActorType.SERVICE, id=name, label=name)

    @classmethod
    def system(cls, label: str = "system") -> Actor:
        return cls(type=ActorType.SYSTEM, label=label)

    @classmethod
    def anonymous(cls) -> Actor:
        return cls(type=ActorType.ANONYMOUS)

    @classmethod
    def for_principal(cls, principal: Any, auth: Any) -> Actor:
        """The actor for a principal (user or service account) and its credential (session or API key)."""
        is_api_key = auth is not None and getattr(auth, "is_api_key", False)
        if getattr(principal, "is_service_account", False):
            label = f"{principal.name} ({auth.prefix})" if is_api_key else principal.name
            return cls(type=ActorType.SERVICE_ACCOUNT, id=str(principal.pk), label=label)
        if is_api_key:
            return cls(
                type=ActorType.API_KEY,
                id=str(auth.pk),
                label=f"{auth.prefix} ({principal.email})",
                user_id=principal.pk,
            )
        return cls.for_user(principal)

    @classmethod
    def from_request(cls, request: Any) -> Actor:
        """Build the actor from a DRF request authenticated by a session token or an API key."""
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return cls.anonymous()
        return cls.for_principal(user, getattr(request, "auth", None))
