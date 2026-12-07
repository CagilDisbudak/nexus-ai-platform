"""Test double for the control plane's ``POST /internal/v1/authorize`` contract (ADR-0014).

Service suites replace their ``ControlPlaneAuthorizer`` with ``FakeAuthorizer``; the endpoint itself is
tested in the control-plane suite. Non-members receive 404 and unknown tokens 401, as in production.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError


@dataclass
class Principal:
    user_id: uuid.UUID
    email: str
    organization_id: uuid.UUID
    permissions: frozenset[str]
    workspaces: dict[uuid.UUID, str]
    api_key_id: uuid.UUID | None = None
    acting_service: str | None = None
    delegation_reference: str | None = None
    subject_type: str = "user"


@dataclass
class FakeAuthorizer:
    principals: dict[str, Principal] = field(default_factory=dict)
    calls: int = 0
    # Feature flags turned off (by key) for every workspace; all others are on.
    disabled_features: set[str] = field(default_factory=set)

    async def feature_enabled(
        self, organization_id: uuid.UUID, workspace_id: uuid.UUID | None, key: str
    ) -> bool:
        return key not in self.disabled_features

    async def authorize(
        self, token: str, *, organization_id: uuid.UUID | None, workspace_id: uuid.UUID | None
    ) -> AuthContext:
        self.calls += 1
        principal = self.principals.get(token)
        if principal is None:
            raise ProblemError(401, "authentication_failed", "Invalid token.")
        if organization_id is not None and organization_id != principal.organization_id:
            raise ProblemError(404, "not_found", "Not found.")
        classification = None
        if workspace_id is not None:
            if workspace_id not in principal.workspaces:
                raise ProblemError(404, "not_found", "Not found.")
            classification = principal.workspaces[workspace_id]
        scoped = organization_id is not None or workspace_id is not None
        return AuthContext(
            principal_type="api_key" if principal.api_key_id else "user",
            user_id=principal.user_id,
            email=principal.email,
            display_name=principal.email.split("@")[0],
            api_key_id=principal.api_key_id,
            api_key_prefix="abcdefghijkl" if principal.api_key_id else None,
            organization_id=principal.organization_id if scoped else None,
            workspace_id=workspace_id,
            workspace_slug="ws" if workspace_id else None,
            data_classification=classification,
            permissions=principal.permissions if scoped else frozenset(),
            acting_service=principal.acting_service,
            delegation_reference=principal.delegation_reference,
            subject_type=principal.subject_type,
        )


def add_principal(
    authorizer: FakeAuthorizer,
    *,
    organization_id: uuid.UUID,
    workspaces: dict[uuid.UUID, str],
    permissions: frozenset[str],
    api_key: bool = False,
) -> tuple[str, uuid.UUID]:
    token = f"token-{uuid.uuid4().hex}"
    user_id = uuid.uuid4()
    authorizer.principals[token] = Principal(
        user_id=user_id,
        email=f"{user_id.hex[:8]}@example.com",
        organization_id=organization_id,
        permissions=permissions,
        workspaces=workspaces,
        api_key_id=uuid.uuid4() if api_key else None,
    )
    return token, user_id
