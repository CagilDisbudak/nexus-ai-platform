"""Job processing: outcomes, crash replay, waits, retries, error edges, saga compensation, approvals."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from nexus_workflows.models import JobRecord, PendingApproval, SagaStep
from sqlalchemy import select

from tests.conftest import Env, graph, problem

pytestmark = pytest.mark.anyio


def node(node_id: str, node_type: str, **extra: object) -> dict[str, object]:
    return {"id": node_id, "type": node_type, **extra}


async def records(env: Env) -> list[JobRecord]:
    async with env.engine.sessions() as session:
        return list((await session.scalars(select(JobRecord))).all())


async def test_condition_job_completes_with_its_result(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(node("check", "condition", config={"expression": "amount > 100"})),
        inputs={"amount": 250},
    )
    job_id = w.job(run_id, "check", "nexus.condition")

    assert await env.engine.poll_once() == 1

    assert w.completed[job_id] == {"check_result": True}
    [record] = await records(env)
    assert record.status == "succeeded"
    assert record.attempts == 1


async def test_job_variables_override_inputs_and_templates_render(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(
            node(
                "tx",
                "transform",
                config={"assignments": {"total": "amount * 2", "label": "upper(name)"}},
            )
        ),
        inputs={"amount": 1, "name": "x"},
    )
    job_id = w.job(run_id, "tx", "nexus.transform", amount=21, name="nexus")

    await env.engine.poll_once()

    assert w.completed[job_id] == {"total": 42, "label": "NEXUS"}


async def test_a_recorded_success_is_replayed_without_running_the_node_again(env: Env) -> None:
    """A crash between recording and completing: the redelivered job completes from the record (BPM-004)."""
    w = env.world
    calls: list[httpx.Request] = []

    def completion(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Summary"}}]})

    w.route("POST", "/api/v1/llm/chat/completions", completion)
    run_id = w.run(graph(node("ask", "llm", config={"prompt": "Hi", "output_variable": "answer"})))
    job_id = w.job(run_id, "ask", "nexus.llm")
    await env.engine.poll_once()
    assert len(calls) == 1
    # Flowable redelivers the same job (for example the completion was lost).
    w.jobs["nexus.llm"] = [
        {
            "id": job_id,
            "processInstanceId": f"pi-{run_id.hex[:8]}",
            "elementId": "ask",
            "executionId": "ex",
            "retries": 3,
            "variables": [{"name": "nexus_run_id", "value": str(run_id)}],
        }
    ]
    del w.completed[job_id]

    await env.engine.poll_once()

    assert len(calls) == 1, "the LLM must not be called twice"
    assert w.completed[job_id] == {"answer": "Summary"}


async def test_inactive_runs_are_left_alone(env: Env) -> None:
    w = env.world
    run_id = w.run(graph(node("check", "condition", config={"expression": "true"})), active=False)
    job_id = w.job(run_id, "check", "nexus.condition")

    await env.engine.poll_once()

    assert job_id not in w.completed
    assert w.failed == []
    assert await records(env) == []


async def test_jobs_without_a_nexus_run_are_rejected(env: Env) -> None:
    w = env.world
    w.jobs["nexus.condition"] = [
        {"id": "foreign", "processInstanceId": "p", "elementId": "x", "retries": 3, "variables": []}
    ]

    await env.engine.poll_once()

    assert w.failed == [
        {
            "job_id": "foreign",
            "workerId": "test-worker",
            "errorMessage": "Not a NexusAI workflow run.",
            "retries": 0,
            "retryTimeout": "PT60S",
        }
    ]


async def test_retryable_failures_back_off_until_the_retry_policy_is_spent(env: Env) -> None:
    w = env.world
    w.route("POST", "/api/v1/llm/chat/completions", lambda _r: problem(503, "provider_unavailable"))
    run_id = w.run(
        graph(
            node(
                "ask",
                "llm",
                config={"prompt": "Hi"},
                retry={"max_attempts": 1, "backoff_seconds": 10},
            ),
        )
    )
    first = w.job(run_id, "ask", "nexus.llm")

    await env.engine.poll_once()

    [retry] = w.failed
    assert retry["job_id"] == first
    assert retry["retries"] == 3  # the worker's own policy decides; Flowable's counter is not spent
    assert 8 <= int(retry["retryTimeout"].removeprefix("PT").removesuffix("S")) <= 12
    [record] = await records(env)
    assert (record.status, record.attempts) == ("retrying", 1)

    # The re-offered job (same ID) fails again: the policy allows one retry, so the run fails.
    w.jobs["nexus.llm"] = [
        {
            "id": first,
            "processInstanceId": f"pi-{run_id.hex[:8]}",
            "elementId": "ask",
            "retries": 3,
            "variables": [{"name": "nexus_run_id", "value": str(run_id)}],
        }
    ]
    await env.engine.poll_once()

    [report] = w.reports
    assert report["kind"] == "failed"
    assert report["details"]["code"] == "provider_unavailable"
    assert report["details"]["node"] == "ask"
    [record] = await records(env)
    assert (record.status, record.attempts) == ("failed", 2)


async def test_external_writes_never_retry(env: Env) -> None:
    w = env.world
    w.route(
        "POST", "/api/v1/integrations/tools/invoke", lambda _r: problem(503, "upstream_unavailable")
    )
    run_id = w.run(
        graph(
            node(
                "push",
                "mcp_tool",
                config={"server": "github", "tool": "create_issue", "arguments": {}},
                retry={"max_attempts": 5},
            )
        )
    )
    w.job(run_id, "push", "nexus.mcp_tool")

    await env.engine.poll_once()

    assert [r for r in w.failed if r["retries"] > 0] == []
    assert w.reports[0]["kind"] == "failed"
    assert w.reports[0]["details"]["code"] == "upstream_unavailable"


async def test_an_error_edge_turns_the_failure_into_a_bpmn_error(env: Env) -> None:
    w = env.world
    w.route(
        "POST",
        "/api/v1/knowledge/query",
        lambda _r: problem(403, "permission_denied", "No access."),
    )
    run_id = w.run(
        graph(
            node("ask", "rag", config={"question": "q"}),
            node("handle", "error_handler"),
            edges=[{"source": "ask", "target": "handle", "kind": "error"}],
        )
    )
    job_id = w.job(run_id, "ask", "nexus.rag")

    await env.engine.poll_once()

    assert w.bpmn_errors == [
        {
            "job_id": job_id,
            "code": "nexus_error",
            "variables": {
                "nexus_error_code": "permission_denied",
                "nexus_error_message": "No access.",
                "nexus_error_node": "ask",
            },
        }
    ]
    assert w.reports == []


async def test_delegation_is_used_for_every_platform_call(env: Env) -> None:
    w = env.world
    w.route(
        "POST",
        "/api/v1/knowledge/query",
        {
            "status": "answered",
            "answer": "42",
            "citations": [{"document_title": "Guide", "page": 3, "x": 1}],
        },
    )
    run_id = w.run(
        graph(node("ask", "rag", config={"question": "{{q}}", "output_variable": "out"}))
    )
    job_id = w.job(run_id, "ask", "nexus.rag", q="Meaning?")

    await env.engine.poll_once()

    [call] = w.service_calls
    assert call.headers["authorization"] == "Bearer delegated"
    assert json.loads(call.content)["question"] == "Meaning?"
    assert json.loads(call.content)["workspace_id"] == str(w.workspace_id)
    assert w.completed[job_id]["out"]["citations"] == [
        {"document_title": "Guide", "filename": None, "section": None, "page": 3}
    ]


async def test_a_refused_delegation_fails_the_run(env: Env) -> None:
    w = env.world
    w.delegation_refusal = problem(403, "permission_denied", "The starter lost workflow:execute.")
    run_id = w.run(graph(node("check", "condition", config={"expression": "true"})))
    w.job(run_id, "check", "nexus.condition")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "delegation_refused"


async def test_an_unavailable_control_plane_defers_the_job(env: Env) -> None:
    w = env.world
    w.delegation_refusal = problem(503, "unavailable")
    run_id = w.run(graph(node("check", "condition", config={"expression": "true"})))
    job_id = w.job(run_id, "check", "nexus.condition")

    await env.engine.poll_once()

    assert w.failed[0]["job_id"] == job_id
    assert w.failed[0]["retries"] == 3
    assert w.reports == []


async def test_mcp_tool_waits_for_its_approval_then_runs_once_approved(env: Env) -> None:
    w = env.world
    approval_id = str(uuid.uuid4())
    bodies: list[dict[str, object]] = []

    def invoke(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "approval_id" not in body:
            return problem(409, "approval_required", approval={"id": approval_id})
        if len(bodies) == 2:
            return problem(409, "approval_pending", approval_status="pending")
        return httpx.Response(
            200,
            json={
                "content": "created",
                "risk_category": "external_write",
                "invocation_id": "inv-1",
            },
        )

    w.route("POST", "/api/v1/integrations/tools/invoke", invoke)
    run_id = w.run(
        graph(
            node(
                "push",
                "mcp_tool",
                config={"server": "github", "tool": "create_issue", "output_variable": "issue"},
            )
        )
    )
    job_id = w.job(run_id, "push", "nexus.mcp_tool")

    def redeliver() -> None:
        w.jobs["nexus.mcp_tool"] = [
            {
                "id": job_id,
                "processInstanceId": f"pi-{run_id.hex[:8]}",
                "elementId": "push",
                "retries": 3,
                "variables": [{"name": "nexus_run_id", "value": str(run_id)}],
            }
        ]

    await env.engine.poll_once()
    assert w.failed[-1]["retryTimeout"] == "PT7S"
    redeliver()
    await env.engine.poll_once()  # still pending: waits again without spending an attempt
    redeliver()
    await env.engine.poll_once()

    assert [b.get("approval_id") for b in bodies] == [None, approval_id, approval_id]
    assert w.completed[job_id] == {"issue": {"content": "created", "structured": None}}
    [record] = await records(env)
    assert record.attempts == 1
    async with env.engine.sessions() as session:
        [step] = (await session.scalars(select(SagaStep))).all()
    assert (step.kind, step.reference) == ("irreversible", "inv-1")


async def test_failure_compensates_in_reverse_and_reports_irreversible_effects(env: Env) -> None:
    w = env.world
    w.route("POST", "/api/v1/agents/executions", {"id": "exec-1"})
    w.route("GET", "/api/v1/agents/executions/exec-1", {"status": "COMPLETED", "output": "done"})
    cancelled: list[str] = []

    def cancel(_request: httpx.Request) -> httpx.Response:
        cancelled.append("exec-1")
        return problem(409, "run_finished")

    w.route("POST", "/api/v1/agents/executions/exec-1/cancel", cancel)
    w.route("POST", "/api/v1/knowledge/query", lambda _r: problem(400, "invalid_request"))
    run_id = w.run(
        graph(
            node("plan", "agent", config={"agent": "planner", "prompt": "p"}),
            node("approve", "human_approval", config={"title": "Ship {{name}}"}),
            node("ask", "rag", config={"question": "q"}),
        ),
        inputs={"name": "v2"},
    )
    w.job(run_id, "plan", "nexus.agent")
    await env.engine.poll_once()
    w.job(run_id, "approve", "nexus.human_approval")
    await env.engine.poll_once()
    w.job(run_id, "ask", "nexus.rag")
    await env.engine.poll_once()

    [report] = w.reports
    compensations = report["details"]["compensations"]
    assert [c["kind"] for c in compensations] == ["cancel_approval", "cancel_execution"]
    assert [c["status"] for c in compensations] == ["compensated", "compensated"]
    assert len(w.cancelled_approvals) == 1
    assert cancelled == ["exec-1"]
    async with env.engine.sessions() as session:
        statuses = {s.kind: s.status for s in (await session.scalars(select(SagaStep))).all()}
    assert statuses == {"cancel_approval": "compensated", "cancel_execution": "compensated"}


async def test_human_approval_decision_is_correlated_exactly_once(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(node("approve", "human_approval", config={"title": "Release {{v}}"})),
        inputs={"v": "1"},
    )
    job_id = w.job(run_id, "approve", "nexus.human_approval")
    await env.engine.poll_once()

    approval_id = w.completed[job_id]["approve_approval_id"]
    [request] = w.approval_requests
    assert request["idempotency_key"] == f"workflow:{run_id}:approve"
    assert request["action"]["arguments"]["title"] == "Release 1"
    instance = f"pi-{run_id.hex[:8]}"

    # Not decided yet: nothing is delivered.
    assert await env.engine.sweep_approvals() == 0
    w.approvals[approval_id]["status"] = "approved"
    w.approvals[approval_id]["decisions"] = [{"comment": "Looks good"}]
    # Decided, but the process has not reached its message event yet: retried on the next sweep.
    assert await env.engine.sweep_approvals() == 0
    w.waiting[(instance, "approval_approve")] = "ex-wait"
    assert await env.engine.sweep_approvals() == 1
    assert await env.engine.sweep_approvals() == 0

    assert w.correlated == [
        {
            "execution": "ex-wait",
            "message": "approval_approve",
            "variables": {"approve_decision": "approved", "approve_comment": "Looks good"},
        }
    ]
    async with env.engine.sessions() as session:
        pending = await session.get(PendingApproval, uuid.UUID(approval_id))
    assert pending is not None
    assert (pending.status, pending.decision) == ("correlated", "approved")
    # A late duplicate delivery (Kafka redelivery) changes nothing.
    assert (
        await env.engine.deliver_decision(uuid.UUID(approval_id), "approved", None)
        == "already_delivered"
    )
    assert len(w.correlated) == 1


async def test_rejections_and_expiry_take_the_rejected_path(env: Env) -> None:
    w = env.world
    run_id = w.run(graph(node("approve", "human_approval", config={"title": "t"})))
    job_id = w.job(run_id, "approve", "nexus.human_approval")
    await env.engine.poll_once()
    approval_id = w.completed[job_id]["approve_approval_id"]
    w.waiting[(f"pi-{run_id.hex[:8]}", "approval_approve")] = "ex-wait"

    assert await env.engine.deliver_decision(uuid.UUID(approval_id), "expired", None) == "delivered"

    assert w.correlated[0]["variables"]["approve_decision"] == "rejected"


async def test_a_decision_for_an_ended_process_is_abandoned(env: Env) -> None:
    w = env.world
    run_id = w.run(graph(node("approve", "human_approval", config={"title": "t"})))
    job_id = w.job(run_id, "approve", "nexus.human_approval")
    await env.engine.poll_once()
    approval_id = uuid.UUID(w.completed[job_id]["approve_approval_id"])
    w.active_instances.clear()

    assert await env.engine.deliver_decision(approval_id, "approved", None) == "abandoned"

    async with env.engine.sessions() as session:
        pending = await session.get(PendingApproval, approval_id)
    assert pending is not None
    assert pending.status == "abandoned"
    assert await env.engine.sweep_approvals() == 0


async def test_http_requests_are_off_unless_the_flag_is_enabled(env: Env) -> None:
    w = env.world
    run_id = w.run(graph(node("call", "http_request", config={"url": "https://example.com"})))
    w.job(run_id, "call", "nexus.http_request")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "http_requests_disabled"


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://example.com/x", "invalid_url"),
        ("https://user:pw@example.com/", "invalid_url"),
        ("https://127.0.0.1/admin", "destination_not_allowed"),
        ("https://10.1.2.3/", "destination_not_allowed"),
        ("https://[::1]/", "destination_not_allowed"),
        ("https://169.254.169.254/latest/meta-data", "destination_not_allowed"),
    ],
)
async def test_http_requests_reach_only_public_https_destinations(
    env: Env, url: str, code: str
) -> None:
    w = env.world
    run_id = w.run(
        graph(node("call", "http_request", config={"url": url})), http_requests_enabled=True
    )
    w.job(run_id, "call", "nexus.http_request")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == code


async def test_switch_without_a_match_or_default_fails(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(
            node("route", "switch", config={"cases": [{"id": "big", "expression": "amount > 10"}]})
        ),
        inputs={"amount": 1},
    )
    w.job(run_id, "route", "nexus.switch")

    await env.engine.poll_once()

    assert w.reports[0]["details"]["code"] == "no_matching_case"


async def test_switch_picks_the_first_matching_case(env: Env) -> None:
    w = env.world
    run_id = w.run(
        graph(
            node(
                "route",
                "switch",
                config={
                    "cases": [
                        {"id": "big", "expression": "amount > 10"},
                        {"id": "huge", "expression": "amount > 100"},
                    ],
                    "default_case": "small",
                },
            )
        ),
        inputs={"amount": 500},
    )
    job_id = w.job(run_id, "route", "nexus.switch")

    await env.engine.poll_once()

    assert w.completed[job_id] == {"route_branch": "big"}


async def test_error_handler_compensate_action_runs_the_saga(env: Env) -> None:
    w = env.world
    w.route("POST", "/api/v1/sandboxes", {"id": "sbx-1"})
    w.route(
        "POST",
        "/api/v1/sandboxes/sbx-1/runs",
        {"command": "test", "exit_code": 1, "status": "failed"},
    )
    destroyed: list[str] = []
    w.route(
        "DELETE",
        "/api/v1/sandboxes/sbx-1",
        lambda _r: destroyed.append("sbx-1") or httpx.Response(204),
    )
    run_id = w.run(
        graph(
            node("test", "sandbox_execution", config={"repository": "r", "command": "test"}),
            node("handle", "error_handler", config={"action": "compensate"}),
        )
    )
    w.job(run_id, "test", "nexus.sandbox_execution")
    await env.engine.poll_once()
    job_id = w.job(
        run_id,
        "handle",
        "nexus.error_handler",
        nexus_error_code="tests_failed",
        nexus_error_message="1",
    )

    await env.engine.poll_once()

    assert w.completed[job_id]["nexus_compensate"] is True
    assert destroyed == ["sbx-1"]
    assert w.reports[0]["kind"] == "notification"
