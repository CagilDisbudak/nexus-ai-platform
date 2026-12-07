"""Node handlers at the platform API contracts, templates, and configuration."""

from __future__ import annotations

import json

import httpx
import pytest
from nexus_workflows.config import ConfigurationError, Settings
from nexus_workflows.handlers import render

from tests.conftest import Env, graph, problem

pytestmark = pytest.mark.anyio


def test_render_keeps_lone_placeholder_types_and_serializes_embedded_values() -> None:
    variables = {"n": 3, "user": {"name": "Ada", "tags": ["a"]}}

    assert render("{{ n }}", variables) == 3
    assert render("Hi {{user.name}} {{user.tags}} {{missing}}!", variables) == 'Hi Ada ["a"] !'
    assert render({"list": ["{{n}}", 1]}, variables) == {"list": [3, 1]}
    assert render(None, variables) is None


def test_production_configuration_requires_credentials() -> None:
    with pytest.raises(ConfigurationError, match="NEXUS_WORKFLOWS_BRIDGE_TOKEN"):
        Settings(environment="production", database_url="postgresql://x/y", service_token="t")
    with pytest.raises(ConfigurationError, match="postgresql://"):
        _ = Settings(environment="test", database_url="mysql://x/y").async_database_url
    assert (
        Settings(environment="test", database_url="postgres://u@h/d").async_database_url
        == "postgresql+psycopg://u@h/d"
    )


async def test_notification_reports_the_rendered_message(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(
            {
                "id": "n",
                "type": "notification",
                "config": {"message": "Ticket {{id}} closed", "severity": "warning"},
            }
        ),
        inputs={"id": 7},
    )
    job_id = w.job(run_id, "n", "nexus.notification")

    await env.engine.poll_once()

    assert w.completed[job_id] == {"n_sent": True}
    assert w.reports == [
        {
            "run_id": str(run_id),
            "kind": "notification",
            "details": {"node": "n", "message": "Ticket 7 closed", "severity": "warning"},
        }
    ]


async def test_agent_waits_while_its_execution_waits_for_an_approval(env: Env) -> None:
    w = env.world
    created: list[httpx.Request] = []

    def create(request: httpx.Request) -> httpx.Response:
        created.append(request)
        return httpx.Response(201, json={"id": "exec-9"})

    w.route("POST", "/api/v1/agents/executions", create)
    w.route("GET", "/api/v1/agents/executions/exec-9", {"status": "WAITING_FOR_APPROVAL"})
    run_id = w.run(
        graph({"id": "a", "type": "agent", "config": {"agent": "coder", "prompt": "Fix {{bug}}"}})
    )
    job_id = w.job(run_id, "a", "nexus.agent", bug="#12")

    await env.engine.poll_once()
    assert w.failed[-1]["retryTimeout"] == "PT7S"
    w.route(
        "GET",
        "/api/v1/agents/executions/exec-9",
        {"status": "FAILED", "error_code": "BUDGET_EXCEEDED"},
    )
    w.jobs["nexus.agent"] = [
        {
            "id": job_id,
            "processInstanceId": "p",
            "elementId": "a",
            "retries": 3,
            "variables": [{"name": "nexus_run_id", "value": str(run_id)}],
        }
    ]
    await env.engine.poll_once()

    assert len(created) == 1, "the execution is created once and reused after the wait"
    assert created[0].headers["idempotency-key"] == f"workflow:{run_id}:a"
    assert json.loads(created[0].content)["task"] == "Fix #12"
    assert w.reports[0]["details"]["code"] == "budget_exceeded"


async def test_evaluation_node_waits_for_the_run_and_returns_its_summary(env: Env) -> None:
    w = env.world
    w.route("POST", "/api/v1/knowledge/evaluations/runs", {"id": "ev-1"})
    states = iter(["running", "completed"])
    w.route(
        "GET",
        "/api/v1/knowledge/evaluations/runs/ev-1",
        lambda _r: httpx.Response(200, json={"status": next(states), "summary": {"recall": 0.9}}),
    )
    run_id = w.run(
        graph(
            {
                "id": "e",
                "type": "evaluation",
                "config": {
                    "dataset": "d",
                    "knowledge_bases": ["k"],
                    "strategies": ["classic"],
                    "output_variable": "r",
                },
            }
        )
    )
    job_id = w.job(run_id, "e", "nexus.evaluation")

    await env.engine.poll_once()

    assert w.completed[job_id] == {"r": {"run_id": "ev-1", "summary": {"recall": 0.9}}}


async def test_code_analysis_operations(env: Env) -> None:
    w = env.world
    w.route("GET", "/api/v1/knowledge/repositories/repo/summary", {"files": 3})
    w.route(
        "GET",
        "/api/v1/knowledge/repositories/repo/impact",
        lambda r: httpx.Response(200, json={"path": r.url.params["path"]}),
    )
    w.route(
        "POST",
        "/api/v1/knowledge/repositories/repo/search",
        lambda r: httpx.Response(200, json=[json.loads(r.content)]),
    )
    results = {}
    for operation in ("summary", "impact", "search"):
        run_id = w.run(
            graph(
                {
                    "id": "c",
                    "type": "code_analysis",
                    "config": {
                        "repository": "repo",
                        "operation": operation,
                        "query": "app/x.py",
                        "output_variable": "o",
                    },
                }
            )
        )
        job_id = w.job(run_id, "c", "nexus.code_analysis")
        await env.engine.poll_once()
        results[operation] = w.completed[job_id]["o"]

    assert results == {
        "summary": {"files": 3},
        "impact": {"path": "app/x.py"},
        "search": {"items": [{"query": "app/x.py", "top_k": 10}]},
    }


async def test_a_rejected_hub_approval_fails_the_tool_node(env: Env) -> None:
    w = env.world
    calls = iter(
        [
            problem(409, "approval_required", approval={"id": "ap-1"}),
            problem(
                409, "approval_not_approved", "Rejected by a reviewer.", approval_status="rejected"
            ),
        ]
    )
    w.route("POST", "/api/v1/integrations/tools/invoke", lambda _r: next(calls))
    run_id = w.run(graph({"id": "t", "type": "mcp_tool", "config": {"server": "s", "tool": "x"}}))
    job_id = w.job(run_id, "t", "nexus.mcp_tool")
    await env.engine.poll_once()
    w.jobs["nexus.mcp_tool"] = [
        {
            "id": job_id,
            "processInstanceId": "p",
            "elementId": "t",
            "retries": 3,
            "variables": [{"name": "nexus_run_id", "value": str(run_id)}],
        }
    ]

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "approval_rejected"


async def test_tool_errors_fail_the_node(env: Env) -> None:
    w = env.world
    w.route(
        "POST",
        "/api/v1/integrations/tools/invoke",
        {"is_error": True, "content": "Repository not found", "risk_category": "read_only"},
    )
    run_id = w.run(graph({"id": "t", "type": "mcp_tool", "config": {"server": "s", "tool": "x"}}))
    w.job(run_id, "t", "nexus.mcp_tool")

    await env.engine.poll_once()

    assert w.reports[0]["details"] | {"compensations": []} == {
        "node": "t",
        "code": "tool_error",
        "message": "Repository not found",
        "compensations": [],
    }


async def test_unknown_nodes_fail_the_run(env: Env) -> None:
    w = env.world
    run_id = w.run(graph({"id": "x", "type": "condition"}))
    w.job(run_id, "missing", "nexus.condition")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "unknown_node"


async def test_expression_errors_fail_the_node(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph({"id": "c", "type": "condition", "config": {"expression": "__import__('os')"}})
    )
    w.job(run_id, "c", "nexus.condition")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "expression_error"


async def test_error_handler_fail_action_ends_the_run(env: Env) -> None:
    w = env.world
    run_id = w.run(graph({"id": "h", "type": "error_handler", "config": {"action": "fail"}}))
    w.job(run_id, "h", "nexus.error_handler", nexus_error_code="x", nexus_error_message="broken")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "handled_failure"
    assert "broken" in w.reports[0]["details"]["message"]
