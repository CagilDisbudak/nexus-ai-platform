"""Phase 8 live verification against the running enterprise stack (`make up-enterprise`, http://localhost:8300).

    uv run python scripts/verify_workflows.py

Creates throwaway accounts and an organization on the local stack, restarts the workflow bridge, worker, and agent
engine (Docker Compose), and fails with a message when an acceptance criterion is not met.

AC1: a workflow with a human approval and an approved external write (MCP demo notify_customer) survives restarts
     of the workflow bridge, the agent engine, and the workflow worker without duplicating the external write.
AC2: approval decisions travel control plane outbox -> relay -> Kafka -> worker (processed-event records).
AC3: a failing branch compensates (cancels the pending approval) and reports the irreversible effects honestly.
"""

from __future__ import annotations

import json
import subprocess  # nosec B404 - fixed docker commands
import time
import uuid

import httpx

BASE = "http://localhost:8300"
STAMP = uuid.uuid4().hex[:8]
PASSWORD = "Live-verification-" + uuid.uuid4().hex  # throwaway accounts on the local stack only
c = httpx.Client(base_url=BASE, timeout=60)


def log(*parts: object) -> None:
    print(time.strftime("%H:%M:%S"), *parts, flush=True)


def check(response: httpx.Response, *codes: int) -> dict:
    if response.status_code not in (codes or (200, 201)):
        raise SystemExit(
            f"{response.request.method} {response.request.url} -> {response.status_code}: {response.text[:800]}"
        )
    return response.json() if response.content else {}


def register(email: str) -> str:
    body = check(
        c.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": PASSWORD,
                "display_name": email.split("@")[0],
                "refresh_token_transport": "body",
            },
        ),
        201,
    )
    return body["access_token"]


def h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout  # noqa: S603  # nosec B603


def psql(db: str, sql: str) -> str:
    return sh(
        "docker", "exec", "nexus-postgres-1", "psql", "-U", "nexus_admin", "-d", db, "-tAc", sql
    ).strip()


def require(condition: object, message: str) -> None:
    """Fail the verification with a message (asserts are stripped under -O)."""
    if not condition:
        raise SystemExit(f"FAILED: {message}")


def wait_for(what: str, fn, timeout: float = 120.0, interval: float = 1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    raise SystemExit(f"Timed out waiting for {what}")


# --- setup ------------------------------------------------------------------------------------------------
admin = register(f"wf-admin-{STAMP}@example.com")
org = check(
    c.post(
        "/api/v1/organizations",
        json={"name": f"Workflows {STAMP}", "slug": f"wf-{STAMP}"},
        headers=h(admin),
    ),
    201,
)
org_id = org["id"]
workspace_id = check(c.get(f"/api/v1/organizations/{org_id}/workspaces", headers=h(admin)))
workspace_id = (workspace_id["results"] if isinstance(workspace_id, dict) else workspace_id)[0][
    "id"
]
reviewer_email = f"wf-reviewer-{STAMP}@example.com"
reviewer = register(reviewer_email)
check(
    c.post(
        f"/api/v1/organizations/{org_id}/members",
        headers=h(admin),
        json={"email": reviewer_email, "role_assignments": [{"role": "security_reviewer"}]},
    ),
    201,
)
log("org", org_id, "workspace", workspace_id)

server = check(
    c.post(
        "/api/v1/integrations/servers",
        headers=h(admin),
        json={
            "workspace_id": workspace_id,
            "name": "Service desk",
            "key": "desk",
            "transport": "streamable_http",
            "url": "http://mcp-demo-server:8000/mcp",
        },
    ),
    201,
)
tools = check(
    c.get(
        "/api/v1/integrations/tools",
        params={"workspace_id": workspace_id, "server_id": server["id"]},
        headers=h(admin),
    )
)
tools = tools["results"] if isinstance(tools, dict) else tools
by_name = {tool["name"]: tool for tool in tools}
check(
    c.patch(
        f"/api/v1/integrations/tools/{by_name['notify_customer']['id']}",
        headers=h(admin),
        json={"enabled": True, "risk_category": "external_write"},
    )
)
check(
    c.patch(
        f"/api/v1/integrations/tools/{by_name['list_notifications']['id']}",
        headers=h(admin),
        json={"enabled": True, "risk_category": "read_only"},
    )
)
log("MCP demo server registered; notify_customer (external write) and list_notifications enabled")


def notifications(marker: str) -> int:
    result = check(
        c.post(
            "/api/v1/integrations/tools/invoke",
            headers=h(admin),
            json={"workspace_id": workspace_id, "tool": "desk/list_notifications", "arguments": {}},
        )
    )
    data = result.get("structured_content") or json.loads(result.get("content") or "{}")
    items = data.get("notifications") or []
    return sum(1 for item in items if marker in str(item.get("message", "")))


def node(node_id: str, node_type: str, x: int, y: int = 0, **config) -> dict:
    return {
        "id": node_id,
        "type": node_type,
        "label": node_id,
        "config": config,
        "position": {"x": x, "y": y},
    }


def edge(source: str, target: str, kind: str = "next", suffix: str = "") -> dict:
    return {"id": f"{source}__{target}{suffix}", "source": source, "target": target, "kind": kind}


base = f"/api/v1/workspaces/{workspace_id}/workflows"


def publish(name: str, graph: dict) -> dict:
    created = check(c.post(base, headers=h(admin), json={"name": name, "graph": graph}), 201)
    if not created["valid"]:
        raise SystemExit(f"{name} invalid: {created['problems']}")
    version = check(
        c.post(
            f"{base}/{created['id']}/publish",
            headers=h(admin),
            json={"revision": created["revision"]},
        ),
        201,
    )
    log(
        f"published {name} v{version['number']} ({version['process_definition_id']}); BPMN has DI:",
        "BPMNDiagram" in version["bpmn"],
    )
    return created


def run_detail(run_id: str) -> dict:
    return check(
        c.get(f"/api/v1/workspaces/{workspace_id}/workflow-runs/{run_id}", headers=h(admin))
    )


def pending_approval(tool: str) -> dict | None:
    page = check(
        c.get(
            f"/api/v1/organizations/{org_id}/approvals",
            params={"status": "pending"},
            headers=h(reviewer),
        )
    )
    items = page["results"] if isinstance(page, dict) else page
    return next((item for item in items if item["tool"] == tool), None)


def approve(approval: dict) -> None:
    check(
        c.post(
            f"/api/v1/organizations/{org_id}/approvals/{approval['id']}/approve",
            headers=h(reviewer),
            json={"comment": "Verified live."},
        )
    )


def restart(*services: str) -> None:
    log("restarting", ", ".join(services))
    sh("docker", "compose", "--profile", "enterprise", "restart", *services)
    for service in services:
        wait_for(
            f"{service} healthy",
            lambda s=service: (
                "healthy"
                in sh("docker", "inspect", "-f", "{{.State.Health.Status}}", f"nexus-{s}-1")
            ),
            180,
            2,
        )


# --- AC1 + AC2 ----------------------------------------------------------------------------------------------
marker = f"Refund {STAMP}"
graph_a = {
    "inputs": [{"name": "ticket"}],
    "outputs": [],
    "nodes": [
        node("start", "start", 0),
        node("prepare", "transform", 200, assignments={"message": f"'{marker} for ' + ticket"}),
        node(
            "review",
            "human_approval",
            400,
            title="Refund for {{ticket}}",
            details="Send the refund notice.",
        ),
        node(
            "notify",
            "mcp_tool",
            650,
            server="desk",
            tool="notify_customer",
            arguments={"ticket_id": "SD-1001", "message": "{{message}}"},
            output_variable="sent",
        ),
        node("done", "end", 900),
        node("declined", "end", 650, 200),
    ],
    "edges": [
        edge("start", "prepare"),
        edge("prepare", "review"),
        edge("review", "notify", "approved"),
        edge("review", "declined", "rejected"),
        edge("notify", "done"),
    ],
}
wf_a = publish("Refund notice", graph_a)
started = check(
    c.post(
        f"{base}/{wf_a['id']}/runs",
        headers=h(admin),
        json={"inputs": {"ticket": "SD-1001"}, "idempotency_key": f"a-{STAMP}"},
    ),
    201,
)
again = check(
    c.post(
        f"{base}/{wf_a['id']}/runs",
        headers=h(admin),
        json={"inputs": {"ticket": "SD-1001"}, "idempotency_key": f"a-{STAMP}"},
    ),
    200,
)
require(again["id"] == started["id"], "idempotent start")
run_id = started["id"]
log("run started", run_id, "(a repeated start with the same key returned the same run)")

human = wait_for("the human approval", lambda: pending_approval("nexusai/workflow.review"), 90)
log("human approval pending:", human["id"])
restart("workflow-bridge", "workflow-worker", "agent-engine")
require(run_detail(run_id)["status"] == "running", "the run survives the restarts")
t0 = time.monotonic()
approve(human)
hub_approval = wait_for(
    "the tool's approval", lambda: pending_approval("desk/notify_customer"), 90, 0.5
)
log(
    f"human decision delivered; the tool call asked for its own approval after {time.monotonic() - t0:.1f}s"
)
require(notifications(marker) == 0, "nothing sent before the tool approval")
restart("workflow-worker", "workflow-bridge")
approve(hub_approval)
final = wait_for(
    "run completion",
    lambda: (lambda d: d if d["status"] in {"completed", "failed"} else None)(run_detail(run_id)),
    180,
    2,
)
log("run", final["status"], "outputs:", final["outputs"])
require(final["status"] == "completed", f"the run should complete: {final}")
sent = notifications(marker)
log("notifications with the marker:", sent)
require(sent == 1, "the approved external write happened exactly once")

events = psql(
    "nexus_control",
    "SELECT count(*) FILTER (WHERE published_at IS NOT NULL) || '/' || count(*) FROM events_domainevent",
)
processed = psql("nexus_workflows", "SELECT count(*) FROM processed_events")
correlated = psql(
    "nexus_workflows",
    f"SELECT status FROM pending_approvals WHERE approval_id = '{uuid.UUID(human['id'])}'",  # noqa: S608 - a parsed UUID
)
log(
    "domain events published/total:",
    events,
    "| worker processed events:",
    processed,
    "| pending approval:",
    correlated,
)
require(correlated == "correlated", "the decision was correlated once")
require(int(processed) >= 1, "the worker recorded processed events")

# --- AC3 -------------------------------------------------------------------------------------------------------
graph_b = {
    "inputs": [],
    "outputs": [],
    "nodes": [
        node("start", "start", 0),
        node("fork", "parallel", 150),
        node("gate", "human_approval", 350, -120, title="Release window"),
        node("pause", "delay", 300, 120, duration="PT5S"),
        node(
            "call",
            "http_request",
            450,
            120,
            method="POST",
            url="https://example.com/hooks",
            output_variable="r",
        ),
        node("merge", "join", 650),
        node("done", "end", 800),
    ],
    "edges": [
        edge("start", "fork"),
        edge("fork", "gate"),
        edge("fork", "pause"),
        edge("pause", "call"),
        edge("gate", "merge", "approved"),
        edge("gate", "merge", "rejected", "_r"),
        edge("call", "merge"),
        edge("merge", "done"),
    ],
}
wf_b = publish("Release with webhook", graph_b)
run_b = check(
    c.post(
        f"{base}/{wf_b['id']}/runs",
        headers=h(admin),
        json={"inputs": {}, "idempotency_key": f"b-{STAMP}"},
    ),
    201,
)
gate = wait_for("the release approval", lambda: pending_approval("nexusai/workflow.gate"), 90)
failed = wait_for(
    "the failed run",
    lambda: (lambda d: d if d["status"] == "failed" else None)(run_detail(run_b["id"])),
    120,
    2,
)
log("run B failed:", failed["error"]["code"], "|", failed["error"]["message"])
for item in failed["error"]["compensations"]:
    log("  compensation:", item["kind"], item["status"], item.get("detail") or "")
status = check(
    c.get(f"/api/v1/organizations/{org_id}/approvals/{gate['id']}", headers=h(reviewer))
)["status"]
log("the pending approval is now:", status)
require(status == "cancelled", "compensation cancelled the pending approval")
log("PHASE 8 LIVE VERIFICATION PASSED")
