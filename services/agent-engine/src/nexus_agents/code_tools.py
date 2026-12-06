"""Handlers of the code, sandbox, and stage-approval tools (Phase 6, ADR-0032).

Code tools read the execution's repository through the knowledge engine; sandbox tools change and test a copy of it
in the sandbox runner (one sandbox per root execution, created on first use). Both are called with the execution's
delegation token, so the requester's permissions apply. Results are trimmed so they fit in a model context, and text
from the repository or the sandbox is data, never instructions.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from sqlalchemy import update

from nexus_agents.clients import UpstreamError
from nexus_agents.models import ToolInvocation
from nexus_agents.runtime import ExecutionStop, emit

if TYPE_CHECKING:
    from nexus_agents.tools import ToolContext

_TEXT_LIMIT = 16_000
_LIST_LIMIT = 300
_APPROVAL_TTL_SECONDS = 86_400


class ToolInputError(Exception):
    """The tool cannot run in this execution (reported to the model as an error result)."""


def _trim(text: str, limit: int = _TEXT_LIMIT) -> tuple[str, bool]:
    return (text, False) if len(text) <= limit else (text[:limit], True)


def _repository_id(ctx: ToolContext) -> uuid.UUID:
    value = (ctx.execution.context or {}).get("repository_id")
    if not value:
        raise ToolInputError(
            "This execution has no repository; start it with context.repository_id."
        )
    return uuid.UUID(str(value))


async def _sandbox_id(ctx: ToolContext) -> uuid.UUID:
    """The root execution's sandbox (the runner creates it once per execution and returns it afterwards)."""
    if ctx.sandbox_id is None:
        sandbox = await ctx.rt.sandboxes.create(
            ctx.token,
            workspace_id=ctx.execution.workspace_id,
            repository_id=_repository_id(ctx),
            execution_id=ctx.execution.root_execution_id,
        )
        ctx.sandbox_id = uuid.UUID(str(sandbox["id"]))
    return ctx.sandbox_id


async def _guard(call: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    try:
        return await call()
    except ToolInputError as exc:
        return {"error": "unavailable", "detail": str(exc)}
    except UpstreamError as exc:
        return {"error": exc.code, "detail": exc.detail}


async def repo_summary(ctx: ToolContext, _args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        summary = await ctx.rt.code.summary(ctx.token, _repository_id(ctx))
        text, truncated = _trim(json.dumps(summary, default=str))
        return {"summary": json.loads(text) if not truncated else text, "truncated": truncated}

    return await _guard(run)


async def repo_tree(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        tree = await ctx.rt.code.tree(ctx.token, _repository_id(ctx))
        files = tree.get("files", tree) if isinstance(tree, dict) else tree
        prefix = str(args.get("path_prefix") or "").strip("/")
        paths = [
            f.get("path") if isinstance(f, dict) else str(f)
            for f in files
            if not prefix
            or str(f.get("path") if isinstance(f, dict) else f).startswith(prefix + "/")
        ]
        return {
            "files": paths[:_LIST_LIMIT],
            "total": len(paths),
            "truncated": len(paths) > _LIST_LIMIT,
        }

    return await _guard(run)


async def read_file(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        data = await ctx.rt.code.file(ctx.token, _repository_id(ctx), str(args["path"]))
        content, truncated = _trim(str(data.get("content", "")))
        return {"path": args["path"], "content": content, "truncated": truncated}

    return await _guard(run)


async def search_code(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        found = await ctx.rt.code.search(
            ctx.token, _repository_id(ctx), str(args["query"]), int(args.get("top_k") or 8)
        )
        results = found.get("results", found) if isinstance(found, dict) else found
        return {"results": results}

    return await _guard(run)


async def code_impact(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        impact = await ctx.rt.code.impact(ctx.token, _repository_id(ctx), {"path": args["path"]})
        text, truncated = _trim(json.dumps(impact, default=str))
        return {"impact": json.loads(text) if not truncated else text, "truncated": truncated}

    return await _guard(run)


async def sandbox_read_file(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        data = await ctx.rt.sandboxes.file(ctx.token, await _sandbox_id(ctx), str(args["path"]))
        content, truncated = _trim(str(data.get("content", "")))
        return {"path": args["path"], "content": content, "truncated": truncated}

    return await _guard(run)


async def sandbox_write_file(
    ctx: ToolContext, args: dict[str, Any], _: uuid.UUID
) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        written = await ctx.rt.sandboxes.write(
            ctx.token, await _sandbox_id(ctx), str(args["path"]), str(args["content"])
        )
        return {"written": True, "path": args["path"], "bytes": written.get("size")}

    return await _guard(run)


async def sandbox_apply_patch(
    ctx: ToolContext, args: dict[str, Any], _: uuid.UUID
) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        result = await ctx.rt.sandboxes.patch(ctx.token, await _sandbox_id(ctx), str(args["patch"]))
        return {"applied": True, "files": result.get("files", [])}

    return await _guard(run)


def _run_result(run: dict[str, Any]) -> dict[str, Any]:
    output, truncated = _trim(str(run.get("stdout") or "") + str(run.get("stderr") or ""), 6_000)
    return {
        "run_id": run.get("id"),
        "exit_code": run.get("exit_code"),
        "duration_ms": run.get("duration_ms"),
        "results": run.get("results"),
        "output_tail": output,
        "output_truncated": truncated
        or bool(run.get("stdout_truncated") or run.get("stderr_truncated")),
        "timed_out": bool(run.get("timed_out")),
    }


async def sandbox_run_tests(
    ctx: ToolContext, _args: dict[str, Any], _: uuid.UUID
) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        return _run_result(await ctx.rt.sandboxes.run(ctx.token, await _sandbox_id(ctx), "tests"))

    return await _guard(run)


async def sandbox_security_scan(
    ctx: ToolContext, _args: dict[str, Any], _: uuid.UUID
) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        return _run_result(
            await ctx.rt.sandboxes.run(ctx.token, await _sandbox_id(ctx), "security_scan")
        )

    return await _guard(run)


async def sandbox_diff(ctx: ToolContext, _args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        result = await ctx.rt.sandboxes.diff(ctx.token, await _sandbox_id(ctx))
        diff = str(result.get("diff") or "")
        shown, truncated = _trim(diff, 60_000)
        return {
            "diff": shown,
            "stat": result.get("stat"),
            "files_changed": result.get("files_changed"),
            "truncated": truncated or bool(result.get("truncated")),
        }

    return await _guard(run)


async def sandbox_commit(ctx: ToolContext, args: dict[str, Any], _: uuid.UUID) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        message = " ".join(str(args["message"]).split())[:200]
        return _run_result(
            await ctx.rt.sandboxes.run(ctx.token, await _sandbox_id(ctx), "commit", message)
        )

    return await _guard(run)


def _canonical_hash(action: dict[str, Any]) -> str:
    """The control plane recomputes this hash (ADR-0028)."""
    encoded = json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


async def request_approval(
    ctx: ToolContext, args: dict[str, Any], invocation_id: uuid.UUID
) -> dict[str, Any]:
    """Wait for a person to approve a stage; the first call asks, the call after the decision reads it."""
    execution = ctx.execution
    stage = str(args["stage"])
    arguments = {
        "stage": stage,
        "summary": str(args["summary"])[:2000],
        "details": str(args.get("details") or "")[:50_000],
        "execution_id": str(execution.root_execution_id),
    }
    action = {
        "organization_id": str(execution.organization_id),
        "workspace_id": str(execution.workspace_id),
        "server": "nexusai",
        "tool": f"sdlc.{stage}",
        "arguments": arguments,
    }
    digest = _canonical_hash(action)
    async with ctx.rt.sessions() as session:
        row = await session.get(ToolInvocation, invocation_id)
    approval_id = row.approval_id if row is not None else None
    if approval_id is None:
        try:
            approval = await ctx.rt.control_plane.create_approval(
                ctx.token,
                workspace_id=execution.workspace_id,
                idempotency_key=f"{execution.id}:{row.call_key if row else invocation_id}:{digest}",
                action=action,
                action_hash=digest,
                tool=f"nexusai/sdlc.{stage}",
                target_resource=f"execution://{execution.root_execution_id}",
                arguments=arguments,
                expected_effects=(
                    "The agent continues with the next stage of the software change."
                    if stage == "plan"
                    else "The agent finalizes the change described in the details."
                ),
                risk_category="internal_write",
                evidence=arguments["summary"],
                execution_id=str(execution.root_execution_id),
                agent_key=ctx.agent_key or None,
                expires_in_seconds=_APPROVAL_TTL_SECONDS,
            )
        except UpstreamError as exc:
            return {"approved": False, "error": exc.code, "detail": exc.detail}
        async with ctx.rt.sessions() as session, session.begin():
            await session.execute(
                update(ToolInvocation)
                .where(ToolInvocation.id == invocation_id)
                .values(status="waiting_approval", approval_id=uuid.UUID(str(approval["id"])))
            )
            emit(
                session,
                execution,
                "approval_requested",
                {
                    "stage": stage,
                    "approval_id": str(approval["id"]),
                    "action_hash": digest,
                    "tool": f"sdlc.{stage}",
                },
            )
        raise ExecutionStop(
            "WAITING_FOR_APPROVAL", "approval_required", f"Waiting for approval of the {stage}."
        )
    try:
        decided = await ctx.rt.control_plane.consume_approval(approval_id, ctx.token, digest)
    except UpstreamError as exc:
        return {
            "approved": False,
            "error": exc.code,
            "detail": exc.detail,
            "approver_comment": exc.extra.get("decision_comment"),
        }
    return {"approved": True, "approver_comment": decided.get("decision_comment")}


CODE_HANDLERS: dict[
    str, Callable[[ToolContext, dict[str, Any], uuid.UUID], Awaitable[dict[str, Any]]]
] = {
    "repo_summary": repo_summary,
    "repo_tree": repo_tree,
    "read_file": read_file,
    "search_code": search_code,
    "code_impact": code_impact,
    "sandbox_read_file": sandbox_read_file,
    "sandbox_write_file": sandbox_write_file,
    "sandbox_apply_patch": sandbox_apply_patch,
    "sandbox_run_tests": sandbox_run_tests,
    "sandbox_security_scan": sandbox_security_scan,
    "sandbox_diff": sandbox_diff,
    "sandbox_commit": sandbox_commit,
    "request_approval": request_approval,
}
