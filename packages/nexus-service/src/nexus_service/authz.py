"""Authorization through the control plane (ADR-0014).

The caller's credential (access token or API key) is forwarded to the control plane's service-authenticated
``POST /internal/v1/authorize``. Positive decisions are cached for a short TTL, which bounds how long a revoked
session or role keeps working here (documented revocation delay). Failures to reach the control plane fail
closed with 503.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import Request

from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

_MAX_CACHE_ENTRIES = 10_000
# Kept as a constant: the literal JSON pair resembles a cloud key file to secret scanners.
SERVICE_ACCOUNT = "service_account"


@dataclass(frozen=True, slots=True)
class AuthContext:
    principal_type: str
    user_id: uuid.UUID
    email: str
    display_name: str
    api_key_id: uuid.UUID | None
    api_key_prefix: str | None
    organization_id: uuid.UUID | None
    workspace_id: uuid.UUID | None
    workspace_slug: str | None
    data_classification: str | None
    permissions: frozenset[str]
    # Set when the credential is a delegation token: the service acting for the principal and its reference
    # (for the agent engine, the execution ID).
    acting_service: str | None = None
    delegation_reference: str | None = None
    # `user` or `service_account` (a service account authenticates with one of its API keys; `user_id` is its ID).
    subject_type: str = "user"

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def workspace_scope(self) -> tuple[uuid.UUID, uuid.UUID, str]:
        """Organization, workspace, and data classification of a workspace-scoped decision."""
        if (
            self.organization_id is None
            or self.workspace_id is None
            or self.data_classification is None
        ):
            raise ProblemError(
                500, "internal_error", "Authorization context lacks a workspace scope."
            )
        return self.organization_id, self.workspace_id, self.data_classification

    def actor(self) -> dict[str, str]:
        if self.subject_type == SERVICE_ACCOUNT:
            return {"type": SERVICE_ACCOUNT, "id": str(self.user_id), "label": self.email}
        if self.api_key_id is not None:
            return {
                "type": "api_key",
                "id": str(self.api_key_id),
                "label": f"{self.api_key_prefix} ({self.email})",
            }
        return {"type": "user", "id": str(self.user_id), "label": self.email}


def _parse(body: dict[str, Any]) -> AuthContext:
    principal = body["principal"]
    organization = body.get("organization") or {}
    workspace = body.get("workspace") or {}
    delegation = principal.get("delegation") or {}
    return AuthContext(
        principal_type=principal["type"],
        user_id=uuid.UUID(principal["user_id"]),
        # Service accounts have no email; their label identifies them.
        email=principal.get("email") or principal.get("label") or "",
        display_name=principal.get("display_name", ""),
        api_key_id=uuid.UUID(principal["api_key_id"]) if principal.get("api_key_id") else None,
        api_key_prefix=principal.get("api_key_prefix"),
        organization_id=uuid.UUID(organization["id"]) if organization.get("id") else None,
        workspace_id=uuid.UUID(workspace["id"]) if workspace.get("id") else None,
        workspace_slug=workspace.get("slug"),
        data_classification=workspace.get("data_classification"),
        permissions=frozenset(body.get("permissions", [])),
        acting_service=delegation.get("service"),
        delegation_reference=delegation.get("reference"),
        subject_type=principal.get("principal_type") or "user",
    )


class ControlPlaneAuthorizer:
    def __init__(
        self, client: httpx.AsyncClient, *, base_url: str, service_token: str, ttl_seconds: float
    ) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/internal/v1/authorize"
        self._flags_url = base_url.rstrip("/") + "/internal/v1/feature-flags"
        self._flags: dict[tuple[uuid.UUID, uuid.UUID | None, str], tuple[float, bool]] = {}
        self._service_token = service_token
        self._ttl = ttl_seconds
        self._cache: OrderedDict[
            tuple[str, uuid.UUID | None, uuid.UUID | None], tuple[float, AuthContext]
        ] = OrderedDict()

    async def authorize(
        self, token: str, *, organization_id: uuid.UUID | None, workspace_id: uuid.UUID | None
    ) -> AuthContext:
        key = (hashlib.sha256(token.encode()).hexdigest(), organization_id, workspace_id)
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None and now - cached[0] < self._ttl:
            return cached[1]

        payload: dict[str, Any] = {"token": token}
        if organization_id is not None:
            payload["organization_id"] = str(organization_id)
        if workspace_id is not None:
            payload["workspace_id"] = str(workspace_id)
        try:
            response = await self._client.post(
                self._url,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._service_token}",
                    "X-Request-ID": get_request_context().correlation_id,
                },
                timeout=5.0,
            )
        except httpx.HTTPError as exc:
            raise ProblemError(
                503, "authorization_unavailable", "The authorization service is unavailable."
            ) from exc

        if response.status_code == 200:
            context = _parse(response.json())
            if self._ttl > 0:
                self._cache[key] = (now, context)
                self._cache.move_to_end(key)
                while len(self._cache) > _MAX_CACHE_ENTRIES:
                    self._cache.popitem(last=False)
            return context
        if response.status_code == 401:
            body = response.json()
            raise ProblemError(
                401,
                str(body.get("code", "authentication_failed")),
                str(body.get("detail", "Authentication failed.")),
                headers={"WWW-Authenticate": 'Bearer realm="nexus"'},
            )
        if response.status_code == 404:
            raise ProblemError(404, "not_found", "Not found.")
        if response.status_code == 400:
            raise ProblemError(
                400, "validation_error", "Invalid organization or workspace identifier."
            )
        raise ProblemError(
            503, "authorization_unavailable", "The authorization service rejected this service."
        )

    async def feature_enabled(
        self, organization_id: uuid.UUID, workspace_id: uuid.UUID | None, key: str
    ) -> bool:
        """Whether a feature flag is on for the workspace (ADR-0039); cached like authorizations."""
        cache_key = (organization_id, workspace_id, key)
        now = time.monotonic()
        cached = self._flags.get(cache_key)
        if cached is not None and now - cached[0] < self._ttl:
            return cached[1]
        params = {"organization_id": str(organization_id), "key": key}
        if workspace_id is not None:
            params["workspace_id"] = str(workspace_id)
        try:
            response = await self._client.get(
                self._flags_url,
                params=params,
                headers={
                    "Authorization": f"Bearer {self._service_token}",
                    "X-Request-ID": get_request_context().correlation_id,
                },
                timeout=5.0,
            )
        except httpx.HTTPError as exc:
            raise ProblemError(
                503, "authorization_unavailable", "The authorization service is unavailable."
            ) from exc
        if response.status_code != 200:
            raise ProblemError(503, "authorization_unavailable", "Feature flags could not be read.")
        enabled = bool(response.json().get("enabled"))
        if self._ttl > 0:
            if len(self._flags) >= _MAX_CACHE_ENTRIES:
                self._flags.clear()
            self._flags[cache_key] = (now, enabled)
        return enabled

    def invalidate(self) -> None:
        self._cache.clear()
        self._flags.clear()


def extract_credential(request: Request) -> str:
    api_key = request.headers.get("x-api-key")
    if api_key:
        return api_key.strip()
    authorization = request.headers.get("authorization", "")
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    raise ProblemError(
        401,
        "not_authenticated",
        "Authentication credentials were not provided.",
        headers={"WWW-Authenticate": 'Bearer realm="nexus"'},
    )
