"""Delegation tokens for evaluation runs (ADR-0022, ADR-0035).

An evaluation run outlives the request that started it, so the knowledge engine exchanges the requester's
credential for a delegation token at the control plane (`POST /internal/v1/delegations`, service token). The
token carries only the scopes the run needs, is bound to the workspace, and is re-validated by the control plane
on every use, so a logout or a removed role stops the run.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

import httpx

from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

QUERY_SCOPE = "knowledge:query"
MODEL_SCOPE = "model:invoke"


@dataclass(frozen=True, slots=True)
class Delegation:
    token: str
    delegation_id: str
    expires_at: datetime
    scopes: list[str]


async def request_delegation(
    client: httpx.AsyncClient,
    *,
    control_plane_url: str,
    service_token: str,
    credential: str,
    workspace_id: uuid.UUID,
    scopes: list[str],
    ttl_seconds: int,
    reference: str,
) -> Delegation:
    try:
        response = await client.post(
            control_plane_url.rstrip("/") + "/internal/v1/delegations",
            json={
                "token": credential,
                "workspace_id": str(workspace_id),
                "scopes": scopes,
                "ttl_seconds": ttl_seconds,
                "reference": reference,
            },
            headers={
                "Authorization": f"Bearer {service_token}",
                "X-Request-ID": get_request_context().correlation_id,
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise ProblemError(
            503, "authorization_unavailable", "The authorization service is unavailable."
        ) from exc
    if response.status_code != 201:
        try:
            problem = response.json()
        except ValueError:
            problem = {}
        status = response.status_code if response.status_code in {400, 401, 403, 404} else 503
        raise ProblemError(
            status,
            str(problem.get("code", "delegation_refused")),
            str(problem.get("detail", "The control plane refused the delegation.")),
        )
    body = response.json()
    return Delegation(
        token=str(body["token"]),
        delegation_id=str(body["delegation_id"]),
        expires_at=datetime.fromisoformat(str(body["expires_at"])),
        scopes=[str(scope) for scope in body["scopes"]],
    )


class DelegationClient:
    """Requests delegations with the knowledge engine's service token."""

    def __init__(
        self, client: httpx.AsyncClient, *, control_plane_url: str, service_token: str
    ) -> None:
        self._client = client
        self._url = control_plane_url
        self._token = service_token

    async def delegate(
        self,
        credential: str,
        *,
        workspace_id: uuid.UUID,
        scopes: list[str],
        ttl_seconds: int,
        reference: str,
    ) -> Delegation:
        return await request_delegation(
            self._client,
            control_plane_url=self._url,
            service_token=self._token,
            credential=credential,
            workspace_id=workspace_id,
            scopes=scopes,
            ttl_seconds=ttl_seconds,
            reference=reference,
        )
