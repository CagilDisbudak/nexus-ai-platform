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
    # The human accountable for the action (the user, or the owner of an API key).
    user_id: uuid.UUID | None = None

    @classmethod
    def for_user(cls, user: Any) -> Actor:
        return cls(type=ActorType.USER, id=str(user.pk), label=user.email, user_id=user.pk)

    @classmethod
    def system(cls, label: str = "system") -> Actor:
        return cls(type=ActorType.SYSTEM, label=label)

    @classmethod
    def anonymous(cls) -> Actor:
        return cls(type=ActorType.ANONYMOUS)

    @classmethod
    def from_request(cls, request: Any) -> Actor:
        """Build the actor from a DRF request authenticated by a session token or an API key."""
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return cls.anonymous()
        auth = getattr(request, "auth", None)
        if auth is not None and getattr(auth, "is_api_key", False):
            return cls(
                type=ActorType.API_KEY,
                id=str(auth.pk),
                label=f"{auth.prefix} ({user.email})",
                user_id=user.pk,
            )
        return cls.for_user(user)
