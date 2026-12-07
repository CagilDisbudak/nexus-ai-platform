"""Node handlers: what each workflow node does when its Flowable external job runs (WF-001, BPM-004, ADR-0036).

A handler receives the node, the run's variables, and a delegation token of the person who started the run, and
returns the variables to set in Flowable. Platform calls go through the same APIs and permission checks as any
other client, so approvals, budgets, data classification, and tenant isolation apply unchanged. External writes
carry idempotency keys derived from the run and the node, so a redelivered job never repeats them.

Outcomes: return variables (success), raise `Wait` (try again later without spending a retry, e.g. a pending hub
approval), or raise `NodeError` (retryable or not; non-retryable errors take the node's error edge or fail the run).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import re
import socket
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from nexus_common.expressions import ExpressionError, compile_expression
from nexus_workflows.clients import ControlPlane, ServiceError, Services
from nexus_workflows.config import Settings

_TEMPLATE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)\s*\}\}")
_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}


class NodeError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retryable = retryable


class Wait(Exception):  # noqa: N818 - a control-flow signal, not an error
    """Re-offer the job later without spending a retry."""

    def __init__(self, seconds: int, reason: str) -> None:
        super().__init__(reason)
        self.seconds = seconds
        self.reason = reason


@dataclass
class NodeContext:
    run_id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    node: dict[str, Any]
    variables: dict[str, Any]
    token: str
    services: Services
    control_plane: ControlPlane
    settings: Settings
    run: dict[str, Any]
    state: dict[str, Any] = field(default_factory=dict)
    saga: list[dict[str, str]] = field(default_factory=list)
    save_state: Callable[[dict[str, Any]], Awaitable[None]] | None = None
    record_approval: Callable[[uuid.UUID], Awaitable[None]] | None = None

    @property
    def node_id(self) -> str:
        return str(self.node["id"])

    @property
    def config(self) -> dict[str, Any]:
        config = self.node.get("config")
        return config if isinstance(config, dict) else {}

    @property
    def key(self) -> str:
        """Idempotency key of this node in this run (DIST-001)."""
        return f"workflow:{self.run_id}:{self.node_id}"

    def compensation(self, kind: str, reference: str, description: str) -> None:
        self.saga.append({"kind": kind, "reference": reference, "description": description[:500]})

    async def persist(self, **values: Any) -> None:
        self.state.update(values)
        if self.save_state is not None:
            await self.save_state(dict(self.state))


def lookup(variables: dict[str, Any], path: str) -> Any:
    value: Any = variables
    for part in path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return None
    return value


def render(value: Any, variables: dict[str, Any]) -> Any:
    """Fill {{variable}} placeholders (dotted paths) in strings, recursively in lists and objects."""
    if isinstance(value, str):
        whole = _TEMPLATE.fullmatch(value.strip())
        if whole:  # a lone placeholder keeps the value's type
            return lookup(variables, whole.group(1))

        def replace(match: re.Match[str]) -> str:
            found = lookup(variables, match.group(1))
            if found is None:
                return ""
            return found if isinstance(found, str) else json.dumps(found, ensure_ascii=False)

        return _TEMPLATE.sub(replace, value)
    if isinstance(value, list):
        return [render(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: render(item, variables) for key, item in value.items()}
    return value


def _expression(source: Any, variables: dict[str, Any], what: str) -> Any:
    try:
        return compile_expression(str(source)).evaluate(variables)
    except ExpressionError as exc:
        raise NodeError("expression_error", f"{what}: {exc}") from exc


def _service_error(exc: ServiceError) -> NodeError:
    return NodeError(exc.code, exc.detail[:500], retryable=exc.retryable)


def _output(ctx: NodeContext, value: Any) -> dict[str, Any]:
    name = ctx.config.get("output_variable")
    return {str(name): value} if name else {}


# --- Logic ------------------------------------------------------------------------------------------------


async def condition(ctx: NodeContext) -> dict[str, Any]:
    return {
        f"{ctx.node_id}_result": bool(
            _expression(ctx.config.get("expression"), ctx.variables, "Condition")
        )
    }


async def switch(ctx: NodeContext) -> dict[str, Any]:
    for case in ctx.config.get("cases") or []:
        if _expression(case.get("expression"), ctx.variables, f"Case {case.get('id')}"):
            return {f"{ctx.node_id}_branch": str(case["id"])}
    default = ctx.config.get("default_case")
    if default:
        return {f"{ctx.node_id}_branch": str(default)}
    raise NodeError("no_matching_case", "No case matched and the switch has no default.")


async def transform(ctx: NodeContext) -> dict[str, Any]:
    assignments = ctx.config.get("assignments") or {}
    scope = dict(ctx.variables)
    result: dict[str, Any] = {}
    for name, source in assignments.items():
        value = _expression(source, scope, f"Assignment {name}")
        scope[name] = value
        result[str(name)] = value
    return result


async def notification(ctx: NodeContext) -> dict[str, Any]:
    message = str(render(ctx.config.get("message", ""), ctx.variables))[:1000]
    try:
        await ctx.control_plane.report(
            ctx.run_id,
            "notification",
            {
                "node": ctx.node_id,
                "message": message,
                "severity": ctx.config.get("severity", "info"),
            },
        )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    return {f"{ctx.node_id}_sent": True}


async def error_handler(ctx: NodeContext) -> dict[str, Any]:
    error = {
        "code": ctx.variables.get("nexus_error_code"),
        "message": ctx.variables.get("nexus_error_message"),
    }
    action = ctx.config.get("action", "record")
    if action == "fail":
        raise NodeError("handled_failure", f"The error handler ended the run: {error['message']}")
    await ctx.control_plane.report(
        ctx.run_id,
        "notification",
        {
            "node": ctx.node_id,
            "severity": "warning",
            "message": f"Handled error {error['code']}: {error['message']}",
        },
    )
    return {
        f"{ctx.node_id}_handled": error,
        **({"nexus_compensate": True} if action == "compensate" else {}),
    }


# --- AI ---------------------------------------------------------------------------------------------------


async def llm(ctx: NodeContext) -> dict[str, Any]:
    body: dict[str, Any] = {
        "workspace_id": str(ctx.workspace_id),
        "messages": [
            {"role": "user", "content": str(render(ctx.config.get("prompt", ""), ctx.variables))}
        ],
        "max_tokens": int(ctx.config.get("max_tokens") or 800),
    }
    if ctx.config.get("model"):
        body["model"] = ctx.config["model"]
    try:
        completion = await ctx.services.call(
            "gateway", "POST", "/api/v1/llm/chat/completions", ctx.token, json=body, timeout=600
        )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    content = ((completion.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return _output(ctx, content)


async def _wait_for_execution(ctx: NodeContext, execution_id: str) -> dict[str, Any]:
    while True:
        try:
            detail = await ctx.services.call(
                "agents", "GET", f"/api/v1/agents/executions/{execution_id}", ctx.token
            )
        except ServiceError as exc:
            raise _service_error(exc) from exc
        if detail.get("status") in _TERMINAL:
            return detail
        if detail.get("status") == "WAITING_FOR_APPROVAL":
            raise Wait(ctx.settings.approval_poll_seconds, "The agent is waiting for an approval.")
        await asyncio.sleep(ctx.settings.task_poll_seconds)


async def agent(ctx: NodeContext) -> dict[str, Any]:
    execution_id = ctx.state.get("execution_id")
    if not execution_id:
        try:
            created = await ctx.services.call(
                "agents",
                "POST",
                "/api/v1/agents/executions",
                ctx.token,
                json={
                    "workspace_id": str(ctx.workspace_id),
                    "agent": ctx.config.get("agent"),
                    "task": str(render(ctx.config.get("prompt", ""), ctx.variables))[:20_000],
                },
                headers={"Idempotency-Key": ctx.key},
            )
        except ServiceError as exc:
            raise _service_error(exc) from exc
        execution_id = str(created["id"])
        await ctx.persist(execution_id=execution_id)
        ctx.compensation("cancel_execution", execution_id, f"Agent execution {execution_id}")
    detail = await _wait_for_execution(ctx, str(execution_id))
    if detail.get("status") != "COMPLETED":
        raise NodeError(
            str(detail.get("error_code") or "agent_failed").lower(),
            str(
                detail.get("error_message") or f"The agent execution ended {detail.get('status')}."
            ),
        )
    return _output(ctx, detail.get("output") or "")


async def rag(ctx: NodeContext) -> dict[str, Any]:
    body: dict[str, Any] = {
        "workspace_id": str(ctx.workspace_id),
        "question": str(render(ctx.config.get("question", ""), ctx.variables))[:2000],
        "mode": ctx.config.get("mode") or "generative",
    }
    if ctx.config.get("strategy"):
        body["strategy"] = ctx.config["strategy"]
    try:
        answer = await ctx.services.call(
            "knowledge", "POST", "/api/v1/knowledge/query", ctx.token, json=body, timeout=600
        )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    return _output(
        ctx,
        {
            "status": answer.get("status"),
            "answer": answer.get("answer") or "",
            "citations": [
                {
                    key: citation.get(key)
                    for key in ("document_title", "filename", "section", "page")
                }
                for citation in answer.get("citations") or []
            ],
        },
    )


async def evaluation(ctx: NodeContext) -> dict[str, Any]:
    run_id = ctx.state.get("evaluation_run")
    if not run_id:
        try:
            created = await ctx.services.call(
                "knowledge",
                "POST",
                "/api/v1/knowledge/evaluations/runs",
                ctx.token,
                json={
                    "workspace_id": str(ctx.workspace_id),
                    "dataset_id": render(ctx.config.get("dataset"), ctx.variables),
                    "knowledge_base_ids": render(ctx.config.get("knowledge_bases"), ctx.variables),
                    "strategies": render(ctx.config.get("strategies"), ctx.variables),
                    "name": f"Workflow run {ctx.run_id}",
                },
            )
        except ServiceError as exc:
            raise _service_error(exc) from exc
        run_id = str(created["id"])
        await ctx.persist(evaluation_run=run_id)
        ctx.compensation("cancel_evaluation", run_id, f"Evaluation run {run_id}")
    while True:
        try:
            current = await ctx.services.call(
                "knowledge", "GET", f"/api/v1/knowledge/evaluations/runs/{run_id}", ctx.token
            )
        except ServiceError as exc:
            raise _service_error(exc) from exc
        if current.get("status") in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(ctx.settings.task_poll_seconds)
    if current["status"] != "completed":
        raise NodeError("evaluation_failed", f"The evaluation run ended {current['status']}.")
    return _output(ctx, {"run_id": run_id, "summary": current.get("summary")})


# --- Code -------------------------------------------------------------------------------------------------


async def code_analysis(ctx: NodeContext) -> dict[str, Any]:
    repository = render(ctx.config.get("repository"), ctx.variables)
    operation = ctx.config.get("operation")
    query = str(render(ctx.config.get("query") or "", ctx.variables))
    base = f"/api/v1/knowledge/repositories/{repository}"
    try:
        if operation == "summary":
            result = await ctx.services.call("knowledge", "GET", f"{base}/summary", ctx.token)
        elif operation == "impact":
            result = await ctx.services.call(
                "knowledge", "GET", f"{base}/impact", ctx.token, params={"path": query}
            )
        else:
            result = await ctx.services.call(
                "knowledge", "POST", f"{base}/search", ctx.token, json={"query": query, "top_k": 10}
            )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    return _output(ctx, result)


async def sandbox_execution(ctx: NodeContext) -> dict[str, Any]:
    sandbox_id = ctx.state.get("sandbox_id")
    if not sandbox_id:
        try:
            created = await ctx.services.call(
                "sandbox",
                "POST",
                "/api/v1/sandboxes",
                ctx.token,
                json={
                    "workspace_id": str(ctx.workspace_id),
                    "execution_id": str(ctx.run_id),
                    "repository_id": render(ctx.config.get("repository"), ctx.variables),
                },
                timeout=300,
            )
        except ServiceError as exc:
            if exc.code == "sandbox_creating":
                raise Wait(5, "The sandbox is being created.") from exc
            raise _service_error(exc) from exc
        sandbox_id = str(created["id"])
        await ctx.persist(sandbox_id=sandbox_id)
        ctx.compensation("destroy_sandbox", sandbox_id, f"Sandbox {sandbox_id}")
    try:
        result = await ctx.services.call(
            "sandbox",
            "POST",
            f"/api/v1/sandboxes/{sandbox_id}/runs",
            ctx.token,
            json={"command": ctx.config.get("command")},
            timeout=900,
        )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    return _output(
        ctx,
        {
            key: result.get(key)
            for key in ("command", "exit_code", "status", "duration_ms", "results")
        },
    )


# --- Integrations and people ------------------------------------------------------------------------------


async def mcp_tool(ctx: NodeContext) -> dict[str, Any]:
    tool = f"{ctx.config.get('server')}/{ctx.config.get('tool')}"
    body: dict[str, Any] = {
        "workspace_id": str(ctx.workspace_id),
        "tool": tool,
        "arguments": render(ctx.config.get("arguments") or {}, ctx.variables),
        "context": {
            "execution_id": str(ctx.run_id),
            "call_key": ctx.node_id,
            "evidence": f"Workflow run {ctx.run_id}, node {ctx.node.get('label') or ctx.node_id}.",
        },
    }
    if ctx.state.get("approval_id"):
        body["approval_id"] = ctx.state["approval_id"]
    try:
        result = await ctx.services.call(
            "hub", "POST", "/api/v1/integrations/tools/invoke", ctx.token, json=body, timeout=900
        )
    except ServiceError as exc:
        approval = (
            exc.extra.get("approval") if isinstance(exc.extra.get("approval"), dict) else None
        )
        if exc.code == "approval_required" and approval:
            await ctx.persist(approval_id=str(approval["id"]))
            raise Wait(
                ctx.settings.approval_poll_seconds, "The tool call waits for an approval."
            ) from exc
        if exc.code in {"approval_pending", "approval_not_approved"} and ctx.state.get(
            "approval_id"
        ):
            status = str(exc.extra.get("approval_status") or exc.extra.get("status") or "pending")
            if status in {"rejected", "changes_requested", "expired", "cancelled"}:
                raise NodeError("approval_" + status, exc.detail) from exc
            raise Wait(
                ctx.settings.approval_poll_seconds, "The tool call waits for an approval."
            ) from exc
        raise _service_error(exc) from exc
    if result.get("risk_category") not in {None, "read_only"}:
        ctx.compensation(
            "irreversible",
            str(result.get("invocation_id")),
            f"{result.get('risk_category')} through {tool} cannot be undone automatically.",
        )
    if result.get("is_error"):
        raise NodeError(
            "tool_error", str(result.get("content") or "The tool reported an error.")[:500]
        )
    return _output(
        ctx, {"content": result.get("content"), "structured": result.get("structured_content")}
    )


async def _public_address(host: str) -> None:
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise NodeError(
                "host_unresolved", f"{host} cannot be resolved.", retryable=True
            ) from exc
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    for address in addresses:
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            raise NodeError("destination_not_allowed", f"{host} resolves to a non-public address.")


async def http_request(ctx: NodeContext) -> dict[str, Any]:
    if not ctx.run.get("http_requests_enabled"):
        raise NodeError(
            "http_requests_disabled",
            "HTTP Request nodes are turned off for this workspace (feature flag workflow_http_requests).",
        )
    method = str(ctx.config.get("method") or "GET").upper()
    url = str(render(ctx.config.get("url", ""), ctx.variables))
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise NodeError(
            "invalid_url", "HTTP Request nodes call absolute https URLs without credentials."
        )
    await _public_address(parts.hostname)
    body = render(ctx.config.get("body"), ctx.variables) if method != "GET" else None
    timeout = float(ctx.node.get("timeout_seconds") or 60)
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as client:
            response = await client.request(method, url, json=body)
    except httpx.HTTPError as exc:
        raise NodeError(
            "request_failed", f"{type(exc).__name__}", retryable=method == "GET"
        ) from exc
    content = response.content[: ctx.settings.http_request_max_bytes]
    try:
        parsed: Any = json.loads(content) if content else None
    except ValueError:
        parsed = content.decode(errors="replace")
    if method != "GET":
        digest = hashlib.sha256(f"{method} {url}".encode()).hexdigest()[:16]
        ctx.compensation(
            "irreversible", digest, f"{method} {parts.hostname}{parts.path} cannot be undone."
        )
    if response.status_code >= 400:
        raise NodeError(
            f"http_{response.status_code}",
            f"{parts.hostname} answered {response.status_code}.",
            retryable=response.status_code >= 500 and method == "GET",
        )
    return _output(ctx, {"status": response.status_code, "body": parsed})


def _action_hash(action: dict[str, Any]) -> str:
    canonical = json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def human_approval(ctx: NodeContext) -> dict[str, Any]:
    title = str(render(ctx.config.get("title", ""), ctx.variables))[:300]
    details = str(render(ctx.config.get("details", ""), ctx.variables))[:2000]
    arguments = {"title": title, "details": details, "run_id": str(ctx.run_id), "node": ctx.node_id}
    action = {
        "organization_id": str(ctx.organization_id),
        "workspace_id": str(ctx.workspace_id),
        "server": "nexusai",
        "tool": f"workflow.{ctx.node_id}",
        "arguments": arguments,
    }
    try:
        approval = await ctx.control_plane.request_approval(
            {
                "token": ctx.token,
                "workspace_id": str(ctx.workspace_id),
                "idempotency_key": ctx.key,
                "action": action,
                "action_hash": _action_hash(action),
                "tool": f"nexusai/workflow.{ctx.node_id}",
                "target_resource": f"workflow-run://{ctx.run_id}/{ctx.node_id}",
                "arguments": arguments,
                "expected_effects": f"The workflow continues on the approved or the rejected path: {title}",
                "risk_category": ctx.config.get("risk") or "internal_write",
                "evidence": details,
                "expires_in_seconds": 7 * 24 * 3600,
            }
        )
    except ServiceError as exc:
        raise _service_error(exc) from exc
    approval_id = uuid.UUID(str(approval["id"]))
    if ctx.record_approval is not None:
        await ctx.record_approval(approval_id)
    ctx.compensation("cancel_approval", str(approval_id), f"Approval request {title}")
    return {f"{ctx.node_id}_approval_id": str(approval_id)}


Handler = Callable[[NodeContext], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, Handler] = {
    "condition": condition,
    "switch": switch,
    "transform": transform,
    "notification": notification,
    "error_handler": error_handler,
    "llm": llm,
    "agent": agent,
    "supervisor": agent,
    "rag": rag,
    "evaluation": evaluation,
    "code_analysis": code_analysis,
    "sandbox_execution": sandbox_execution,
    "mcp_tool": mcp_tool,
    "http_request": http_request,
    "human_approval": human_approval,
}
TOPICS = [f"nexus.{node_type}" for node_type in HANDLERS]
