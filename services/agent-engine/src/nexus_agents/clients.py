"""HTTP clients for the control plane (delegations), the LLM gateway, and the knowledge engine.

Calls made by background workers carry the execution's delegation token, so the gateway and the knowledge
engine apply the requesting principal's own permissions, budgets, and data classification (ADR-0022).
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError


class UpstreamError(Exception):
    """A dependency answered with a problem; `code` and `status` come from its problem details."""

    def __init__(
        self, status: int, code: str, detail: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.extra = extra or {}

    @property
    def retryable(self) -> bool:
        return self.status in {429, 502, 503, 504} or self.code in {"connection_error", "timeout"}


def _problem(response: httpx.Response, default: str) -> UpstreamError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    return UpstreamError(
        response.status_code,
        str(body.get("code", default)),
        str(body.get("detail", response.text[:300])),
        {k: v for k, v in body.items() if k in {"approval", "decision_comment", "errors"}},
    )


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-Request-ID": get_request_context().correlation_id,
    }


@dataclass(frozen=True, slots=True)
class Delegation:
    token: str
    delegation_id: str
    expires_at: datetime
    scopes: list[str]


class ControlPlaneClient:
    def __init__(self, client: httpx.AsyncClient, *, base_url: str, service_token: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/")
        self._service_token = service_token

    async def delegate(
        self,
        credential: str,
        *,
        workspace_id: uuid.UUID,
        scopes: list[str],
        ttl_seconds: int,
        reference: str,
    ) -> Delegation:
        try:
            response = await self._client.post(
                f"{self._url}/internal/v1/delegations",
                json={
                    "token": credential,
                    "workspace_id": str(workspace_id),
                    "scopes": scopes,
                    "ttl_seconds": ttl_seconds,
                    "reference": reference,
                },
                headers=_headers(self._service_token),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise ProblemError(
                503, "authorization_unavailable", "The authorization service is unavailable."
            ) from exc
        if response.status_code != 201:
            problem = _problem(response, "delegation_refused")
            status = problem.status if problem.status in {401, 403, 404} else 503
            raise ProblemError(status, problem.code, problem.detail)
        body = response.json()
        return Delegation(
            token=body["token"],
            delegation_id=body["delegation_id"],
            expires_at=datetime.fromisoformat(body["expires_at"]),
            scopes=list(body["scopes"]),
        )

    async def approval(self, approval_id: uuid.UUID) -> dict[str, Any]:
        """Current state of an approval request (internal API, service token)."""
        try:
            response = await self._client.get(
                f"{self._url}/internal/v1/approvals/{approval_id}",
                headers=_headers(self._service_token),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", "The approval service is unavailable."
            ) from exc
        if response.status_code != 200:
            raise _problem(response, "approval_unavailable")
        result: dict[str, Any] = response.json()
        return result

    async def create_approval(
        self, credential: str, *, workspace_id: uuid.UUID, **fields: Any
    ) -> dict[str, Any]:
        """Ask the approval center for a decision on an exact action (service token + caller credential)."""
        try:
            response = await self._client.post(
                f"{self._url}/internal/v1/approvals",
                json={"token": credential, "workspace_id": str(workspace_id), **fields},
                headers=_headers(self._service_token),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", "The approval service is unavailable."
            ) from exc
        if response.status_code not in {200, 201}:
            raise _problem(response, "approval_refused")
        result: dict[str, Any] = response.json()
        return result

    async def consume_approval(
        self, approval_id: uuid.UUID, credential: str, action_hash: str
    ) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self._url}/internal/v1/approvals/{approval_id}/consume",
                json={"token": credential, "action_hash": action_hash},
                headers=_headers(self._service_token),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", "The approval service is unavailable."
            ) from exc
        if response.status_code != 200:
            raise _problem(response, "approval_refused")
        result: dict[str, Any] = response.json()
        return result

    async def cancel_approval(self, approval_id: uuid.UUID, reason: str) -> None:
        try:
            response = await self._client.post(
                f"{self._url}/internal/v1/approvals/{approval_id}/cancel",
                json={"reason": reason},
                headers=_headers(self._service_token),
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", "The approval service is unavailable."
            ) from exc
        if response.status_code not in {200, 409}:
            raise _problem(response, "approval_unavailable")


@dataclass(frozen=True, slots=True)
class ModelReply:
    content: str
    tool_calls: list[dict[str, Any]]
    finish_reason: str
    model_alias: str
    simulated: bool
    prompt_tokens: int
    completion_tokens: int
    cost_usd: str
    cost_basis: str
    warnings: list[str]


class GatewayClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/api/v1/llm/chat/completions"

    async def complete(self, token: str, body: dict[str, Any], *, timeout: float) -> ModelReply:
        try:
            response = await self._client.post(
                self._url, json=body, headers=_headers(token), timeout=timeout
            )
        except httpx.TimeoutException as exc:
            raise UpstreamError(504, "timeout", "The model call timed out.") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(503, "connection_error", "The LLM gateway is unavailable.") from exc
        if response.status_code != 200:
            raise _problem(response, "llm_gateway_error")
        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        nexus = data.get("nexus") or {}
        usage = data.get("usage") or {}
        cost = nexus.get("cost") or {}
        return ModelReply(
            content=message.get("content") or "",
            tool_calls=list(message.get("tool_calls") or []),
            finish_reason=str(choice.get("finish_reason") or ""),
            model_alias=str(nexus.get("model_alias") or data.get("model") or ""),
            simulated=bool(nexus.get("simulated", False)),
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            cost_usd=str(cost.get("amount_usd", "0")),
            cost_basis=str(cost.get("basis", "none")),
            warnings=[str(w) for w in nexus.get("warnings") or []],
        )


class KnowledgeClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/api/v1/knowledge/query"

    async def search(
        self,
        token: str,
        *,
        workspace_id: uuid.UUID,
        query: str,
        top_k: int,
        knowledge_base_ids: list[uuid.UUID],
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "workspace_id": str(workspace_id),
            "question": query,
            "mode": "extractive",
            "top_k": top_k,
        }
        if knowledge_base_ids:
            body["knowledge_base_ids"] = [str(kb) for kb in knowledge_base_ids]
        try:
            response = await self._client.post(
                self._url, json=body, headers=_headers(token), timeout=60.0
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", "The knowledge engine is unavailable."
            ) from exc
        if response.status_code != 200:
            raise _problem(response, "knowledge_error")
        result: dict[str, Any] = response.json()
        return result


class ApprovalRequiredError(Exception):
    """The hub needs a human approval of this exact call before running it."""

    def __init__(self, approval: dict[str, Any], detail: str) -> None:
        super().__init__(detail)
        self.approval = approval
        self.detail = detail


class HubClient:
    """The MCP hub: the tool catalog and policy-enforced tool calls, with the execution's delegation token."""

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/api/v1/integrations"

    async def catalog(self, token: str, *, workspace_id: uuid.UUID) -> list[dict[str, Any]]:
        try:
            response = await self._client.get(
                f"{self._url}/tools/catalog",
                params={"workspace_id": str(workspace_id)},
                headers=_headers(token),
                timeout=15.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamError(503, "connection_error", "The MCP hub is unavailable.") from exc
        if response.status_code != 200:
            raise _problem(response, "mcp_hub_error")
        result: list[dict[str, Any]] = response.json()
        return result

    async def invoke(self, token: str, body: dict[str, Any], *, timeout: float) -> dict[str, Any]:
        try:
            response = await self._client.post(
                f"{self._url}/tools/invoke", json=body, headers=_headers(token), timeout=timeout
            )
        except httpx.TimeoutException as exc:
            raise UpstreamError(504, "timeout", "The tool call timed out.") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(503, "connection_error", "The MCP hub is unavailable.") from exc
        if response.status_code == 200:
            result: dict[str, Any] = response.json()
            return result
        problem = _problem(response, "mcp_hub_error")
        if problem.code == "approval_required" and "approval" in problem.extra:
            raise ApprovalRequiredError(problem.extra["approval"], problem.detail)
        raise problem


class _JsonClient:
    """A small JSON client for a NexusAI service, called with the execution's delegation token."""

    service = "service"

    def __init__(self, client: httpx.AsyncClient, base_url: str) -> None:
        self._client = client
        self._base = base_url.rstrip("/")

    async def _request(
        self,
        method: str,
        path: str,
        token: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> Any:
        try:
            response = await self._client.request(
                method,
                self._base + path,
                json=json,
                params=params,
                headers=_headers(token),
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise UpstreamError(
                504, "timeout", f"The {self.service} did not answer in time."
            ) from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(
                503, "connection_error", f"The {self.service} is unavailable."
            ) from exc
        if response.status_code >= 400:
            raise _problem(response, f"{self.service.replace(' ', '_')}_error")
        if response.status_code == 204:
            return None
        return response.json()


class CodeClient(_JsonClient):
    """Repositories in the knowledge engine (ADR-0031)."""

    service = "knowledge engine"

    def _repo(self, repository_id: uuid.UUID) -> str:
        return f"/api/v1/knowledge/repositories/{repository_id}"

    async def repository(self, token: str, repository_id: uuid.UUID) -> dict[str, Any]:
        result: dict[str, Any] = await self._request("GET", self._repo(repository_id), token)
        return result

    async def summary(self, token: str, repository_id: uuid.UUID) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", self._repo(repository_id) + "/summary", token
        )
        return result

    async def tree(self, token: str, repository_id: uuid.UUID) -> Any:
        return await self._request("GET", self._repo(repository_id) + "/tree", token)

    async def file(self, token: str, repository_id: uuid.UUID, path: str) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", self._repo(repository_id) + "/files", token, params={"path": path}
        )
        return result

    async def search(self, token: str, repository_id: uuid.UUID, query: str, top_k: int) -> Any:
        return await self._request(
            "POST",
            self._repo(repository_id) + "/search",
            token,
            json={"query": query, "top_k": top_k},
        )

    async def impact(self, token: str, repository_id: uuid.UUID, params: dict[str, Any]) -> Any:
        return await self._request(
            "GET", self._repo(repository_id) + "/impact", token, params=params
        )


class SandboxClient(_JsonClient):
    """The sandbox runner (ADR-0030): one sandbox per root execution."""

    service = "sandbox runner"

    async def create(
        self,
        token: str,
        *,
        workspace_id: uuid.UUID,
        repository_id: uuid.UUID,
        execution_id: uuid.UUID,
        wait_seconds: float = 120.0,
        poll_seconds: float = 2.0,
    ) -> dict[str, Any]:
        """Create or return the execution's sandbox; waits while a parallel call is still building it."""
        body = {
            "workspace_id": str(workspace_id),
            "repository_id": str(repository_id),
            "execution_id": str(execution_id),
        }
        waited = 0.0
        while True:
            try:
                result: dict[str, Any] = await self._request(
                    "POST", "/api/v1/sandboxes", token, json=body, timeout=180.0
                )
                return result
            except UpstreamError as exc:
                if exc.code != "sandbox_creating" or waited >= wait_seconds:
                    raise
            await asyncio.sleep(poll_seconds)
            waited += poll_seconds

    async def file(self, token: str, sandbox_id: uuid.UUID, path: str) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "GET", f"/api/v1/sandboxes/{sandbox_id}/files", token, params={"path": path}
        )
        return result

    async def write(
        self, token: str, sandbox_id: uuid.UUID, path: str, content: str
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "PUT",
            f"/api/v1/sandboxes/{sandbox_id}/files",
            token,
            json={"path": path, "content": content},
        )
        return result

    async def diff(self, token: str, sandbox_id: uuid.UUID) -> dict[str, Any]:
        """The complete diff against the base snapshot (`diff`, `stat`, `files_changed`, `truncated`)."""
        result: dict[str, Any] = await self._request(
            "GET", f"/api/v1/sandboxes/{sandbox_id}/diff", token, timeout=120.0
        )
        return result

    async def patch(self, token: str, sandbox_id: uuid.UUID, patch: str) -> dict[str, Any]:
        result: dict[str, Any] = await self._request(
            "POST", f"/api/v1/sandboxes/{sandbox_id}/patch", token, json={"patch": patch}
        )
        return result

    async def run(
        self, token: str, sandbox_id: uuid.UUID, command: str, message: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"command": command}
        if message is not None:
            body["message"] = message
        result: dict[str, Any] = await self._request(
            "POST", f"/api/v1/sandboxes/{sandbox_id}/runs", token, json=body, timeout=600.0
        )
        return result
