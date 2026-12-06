"""Client for the control plane's approval center (internal API, ADR-0028).

The hub creates approval requests for the exact action it is about to perform and consumes an approval right
before running the tool. The control plane recomputes the action hash, enforces single use, and keeps the
decision history immutable.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError


class ApprovalClient:
    def __init__(self, client: httpx.AsyncClient, *, base_url: str, service_token: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/internal/v1/approvals"
        self._service_token = service_token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._service_token}",
            "X-Request-ID": get_request_context().correlation_id,
        }

    async def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        try:
            return await self._client.post(
                self._url + path, json=body, headers=self._headers(), timeout=10.0
            )
        except httpx.HTTPError as exc:
            raise ProblemError(
                503, "approval_service_unavailable", "The approval service is unavailable."
            ) from exc

    @staticmethod
    def _problem(response: httpx.Response, default: str) -> ProblemError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        code = str(body.get("code", default))
        detail = str(body.get("detail", "The approval service refused the request."))
        if response.status_code in {400, 401, 403, 404, 409}:
            extra = {k: body[k] for k in ("decision_comment",) if k in body}
            return ProblemError(response.status_code, code, detail, extra=extra)
        return ProblemError(
            503, "approval_service_unavailable", "The approval service is unavailable."
        )

    async def create(
        self, credential: str, *, workspace_id: uuid.UUID, **fields: Any
    ) -> dict[str, Any]:
        body = {"token": credential, "workspace_id": str(workspace_id), **fields}
        response = await self._post("", body)
        if response.status_code not in {200, 201}:
            raise self._problem(response, "approval_refused")
        result: dict[str, Any] = response.json()
        return result

    async def consume(
        self, approval_id: uuid.UUID, credential: str, action_hash: str
    ) -> dict[str, Any]:
        response = await self._post(
            f"/{approval_id}/consume", {"token": credential, "action_hash": action_hash}
        )
        if response.status_code != 200:
            raise self._problem(response, "approval_refused")
        result: dict[str, Any] = response.json()
        return result
