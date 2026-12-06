"""Agentic SDLC (DEMO-001) through the real engine: stages, two approvals, one sandbox, one pull request, a report."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update

from nexus_agents.main import poll_approvals
from nexus_agents.models import Execution
from tests.conftest import Env, Tenant, WorkerKilled, call, detail, reply, submit

pytestmark = pytest.mark.anyio

PR_TOOL = "mcp__desk__create_pull_request"
VIEWS = "def daily_limit(request, pk):\n    return Response(service.limit(pk))\n"
NEW_VIEWS = (
    VIEWS
    + "\n\ndef update_daily_limit(request, pk):\n    return Response(service.update_limit(pk, request.data))\n"
)

ROLES = {
    "Agentic SDLC lead": "sdlc",
    "Code Intelligence agent": "code-intelligence",
    "Architect agent": "architect",
    "Developer agent": "developer",
    "QA agent": "qa",
    "Security agent": "security",
    "Reviewer agent": "reviewer",
    "Documentation agent": "documentation",
}


def _role(body: dict[str, Any]) -> str:
    system = body["messages"][0]["content"]
    return next(role for marker, role in ROLES.items() if marker in system)


def _results(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [json.loads(m["content"]) for m in body["messages"] if m["role"] == "tool"]


SPECIALISTS: dict[str, list[dict[str, Any]]] = {
    "code-intelligence": [call("repo_summary", {})],
    "architect": [call("read_file", {"path": "accounts/views.py"})],
    "developer": [call("sandbox_write_file", {"path": "accounts/views.py", "content": NEW_VIEWS})],
    "qa": [
        call(
            "sandbox_write_file",
            {"path": "tests/test_limit.py", "content": "def test_limit_update():\n    pass\n"},
        ),
        call("sandbox_run_tests", {}),
    ],
    "security": [call("sandbox_security_scan", {})],
    "reviewer": [call("sandbox_diff", {})],
    "documentation": [
        call("sandbox_write_file", {"path": "docs/daily-limit.md", "content": "# Daily limit\n"})
    ],
}


def sdlc_responder(*, pr_args: dict[str, Any] | None = None) -> Any:
    def respond(body: dict[str, Any]) -> dict[str, Any]:
        role = _role(body)
        done = _results(body)
        if role != "sdlc":
            steps = SPECIALISTS[role]
            if len(done) < len(steps):
                return reply(f"{role} working.", [steps[len(done)]])
            return reply(f"{role}: done. Results: {json.dumps(done[-1])[:200]}")
        plan = [
            (
                "delegate_to_agent",
                {"agent": "code-intelligence", "task": "Describe the daily limit code."},
            ),
            (
                "delegate_to_agent",
                {"agent": "architect", "task": "Plan the limit update endpoint."},
            ),
            (
                "request_approval",
                {
                    "stage": "plan",
                    "summary": "Add PATCH daily-limit with caps.",
                    "details": "1. Service method. 2. View. 3. Tests.",
                },
            ),
            ("delegate_to_agent", {"agent": "developer", "task": "Implement the approved plan."}),
            ("delegate_to_agent", {"agent": "qa", "task": "Test the change."}),
            ("delegate_to_agent", {"agent": "security", "task": "Scan the change."}),
            ("delegate_to_agent", {"agent": "reviewer", "task": "Review the diff."}),
            ("delegate_to_agent", {"agent": "documentation", "task": "Document the endpoint."}),
            ("sandbox_diff", {}),
        ]
        if len(done) < len(plan):
            name, args = plan[len(done)]
            return reply(f"Stage {len(done) + 1}.", [call(name, args)])
        if len(done) == len(plan):
            patch = done[-1]["diff"]
            args = pr_args or {
                "repository": "banking-api",
                "branch": "nexus/daily-limit-update",
                "title": "Add a secure daily limit update endpoint",
                "body": "Implements the requirement.",
                "patch": patch,
            }
            return reply("Opening the pull request for approval.", [call(PR_TOOL, args)])
        if len(done) == len(plan) + 1:
            return reply(
                "Committing locally.",
                [call("sandbox_commit", {"message": "Add daily limit update"})],
            )
        if len(done) == len(plan) + 2:
            return reply(
                "Writing the report.",
                [call("create_report", {"title": "SDLC report", "content": "# Done"})],
            )
        return reply(f"Finished. Pull request result: {json.dumps(done[-3])[:300]}")

    return respond


async def _install(env: Env, tenant: Tenant) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []

    def open_pr(args: dict[str, Any]) -> dict[str, Any]:
        created.append(args)
        return {
            "created": True,
            "pull_request": {
                "number": len(created),
                "url": "demo://code-hosting/pr/1",
                "branch": args["branch"],
            },
        }

    env.hub.add(
        "desk/create_pull_request", "external_write", open_pr, description="Open a pull request."
    )
    response = await env.client.post(
        "/api/v1/agents/defaults",
        params={"workspace_id": str(tenant.workspace_id), "set": "sdlc"},
        headers=tenant.headers,
    )
    assert response.status_code == 200, response.text
    agents = {a["key"]: a for a in response.json()}
    assert set(agents) == set(ROLES.values())
    assert agents["sdlc"]["current_version"]["config"]["mcp_tools"] == ["desk/create_pull_request"]
    return created


def _repository(env: Env) -> uuid.UUID:
    repository_id = uuid.uuid4()
    env.code.repositories[repository_id] = {
        "accounts/views.py": VIEWS,
        "README.md": "# Banking API\n",
    }
    return repository_id


async def _approve_waiting(env: Env, tenant: Tenant, execution_id: str) -> str:
    tree = await detail(env, tenant, execution_id)
    calls = list(tree["tool_invocations"])
    for child in tree["children"]:
        calls += (await detail(env, tenant, child["id"]))["tool_invocations"]
    approval_id = next(c["approval_id"] for c in calls if c["status"] == "waiting_approval")
    env.control_plane.decide(approval_id, "approved", "Looks right.")
    assert await poll_approvals(env.state) == 1
    return str(approval_id)


async def test_agentic_sdlc_end_to_end(env: Env, tenant: Tenant) -> None:
    """Phase 6 acceptance criteria 1 and 3 at the engine level."""
    prs = await _install(env, tenant)
    repository_id = _repository(env)
    env.sandboxes.test_failures = 0
    env.gateway.responder = sdlc_responder()
    execution = (
        await submit(
            env,
            tenant,
            "sdlc",
            "Add a secure endpoint to update the daily transaction limit.",
            context={"repository_id": str(repository_id)},
        )
    ).json()
    assert execution["context"] == {"repository_id": str(repository_id)}

    # Stage 5: the plan waits for a person; nothing has touched the sandbox yet.
    assert await env.run(execution["id"]) == "WAITING_FOR_APPROVAL"
    assert env.sandboxes.created == 0
    plan_approval = await _approve_waiting(env, tenant, execution["id"])
    assert env.control_plane.approvals[uuid.UUID(plan_approval)]["tool"] == "nexusai/sdlc.plan"

    # Stages 6 to 11: implementation, tests, scan, review, docs, then the pull request waits for its own approval.
    assert await env.run(execution["id"]) == "WAITING_FOR_APPROVAL"
    assert prs == []  # no pull request without approval
    assert env.sandboxes.created == 1  # one sandbox shared by every agent of the tree
    sandbox = env.sandboxes.sandboxes[uuid.UUID(execution["id"])]
    assert sandbox["files"]["accounts/views.py"] == NEW_VIEWS
    assert "tests/test_limit.py" in sandbox["files"]
    assert "docs/daily-limit.md" in sandbox["files"]
    await _approve_waiting(env, tenant, execution["id"])

    # The worker dies right after the pull request was created; the resumed run does not create a second one.
    env.gateway.kill_on_call = len(env.gateway.calls) + 1
    with pytest.raises(WorkerKilled):
        await env.run(execution["id"])
    assert len(prs) == 1
    async with env.state.rt.sessions() as session, session.begin():
        await session.execute(
            update(Execution)
            .where(Execution.id == uuid.UUID(execution["id"]))
            .values(heartbeat_at=datetime.now(UTC) - timedelta(minutes=10))
        )
    assert await env.run(execution["id"]) == "COMPLETED"
    assert len(prs) == 1
    assert prs[0]["patch"].startswith(
        "diff --git a/accounts/views.py"
    )  # the approval covered this exact patch
    assert env.sandboxes.runs.count("commit") == 1

    report = await env.client.get(
        f"/api/v1/agents/executions/{execution['id']}/report", headers=tenant.headers
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["execution"]["status"] == "COMPLETED"
    assert {a["agent_key"] for a in body["agents"]} == set(ROLES.values())
    assert body["model_calls"] >= 20
    assert body["tokens_used"] > 0
    assert body["tests"]["passed"] == 7
    assert body["security"]["counts"]["HIGH"] == 0
    assert body["diff_stat"] == "3 file(s) changed"
    assert [p["number"] for p in body["pull_requests"]] == [1]
    assert {a["status"] for a in body["approvals"]} == {"completed"}
    assert len(body["approvals"]) == 2
    tools = {t["tool"]: t for t in body["tool_calls"]}
    assert tools[PR_TOOL]["completed"] == 1
    assert tools["request_approval"]["completed"] == 1
    assert body["artifacts"][0]["title"] == "SDLC report"
    assert body["audit_actions"]["execution.submitted"] == 1
    assert body["audit_actions"]["agent.tool_invoked"] >= 5


async def test_rejected_change_opens_no_pull_request(env: Env, tenant: Tenant) -> None:
    prs = await _install(env, tenant)
    repository_id = _repository(env)
    env.gateway.responder = sdlc_responder()
    execution = (
        await submit(
            env, tenant, "sdlc", "Add the endpoint.", context={"repository_id": str(repository_id)}
        )
    ).json()
    assert await env.run(execution["id"]) == "WAITING_FOR_APPROVAL"
    await _approve_waiting(env, tenant, execution["id"])
    assert await env.run(execution["id"]) == "WAITING_FOR_APPROVAL"
    tree = await detail(env, tenant, execution["id"])
    pending = next(
        c["approval_id"] for c in tree["tool_invocations"] if c["status"] == "waiting_approval"
    )
    env.control_plane.decide(
        pending, "rejected", "The cap must be configurable per customer segment."
    )
    assert await poll_approvals(env.state) == 1
    assert await env.run(execution["id"]) == "COMPLETED"
    assert prs == []
    final = await detail(env, tenant, execution["id"])
    refused = next(c for c in final["tool_invocations"] if c["tool"] == PR_TOOL)
    assert refused["status"] == "denied"
    assert (
        refused["result"]["approver_comment"]
        == "The cap must be configurable per customer segment."
    )


async def test_repository_context_is_required_and_checked(env: Env, tenant: Tenant) -> None:
    await _install(env, tenant)
    unknown = await submit(env, tenant, "sdlc", "x", context={"repository_id": str(uuid.uuid4())})
    assert unknown.status_code == 400
    assert unknown.json()["code"] == "unknown_repository"
    env.gateway.responder = lambda body: (
        reply("Reading.", [call("repo_summary", {})])
        if not _results(body)
        else reply(json.dumps(_results(body)[-1]))
    )
    execution = (await submit(env, tenant, "code-intelligence", "Summarize")).json()
    assert await env.run(execution["id"]) == "COMPLETED"
    result = (await detail(env, tenant, execution["id"]))["tool_invocations"][0]
    assert result["status"] == "failed"
    assert "no repository" in result["result"]["detail"]
