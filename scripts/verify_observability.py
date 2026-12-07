"""Phase 9 live check against `make up-observability` (http://localhost:8300).

    uv run python scripts/verify_observability.py

Runs one agent execution on a simulated model, then shows that the execution ID is the shared identifier across the
execution record, the trace in Jaeger (every service's spans), the gateway's usage record, the logs, and Langfuse.
"""

from __future__ import annotations

import base64
import json
import subprocess  # nosec B404 - fixed docker commands
import time
import uuid

import httpx

BASE = "http://localhost:8300"
STAMP = uuid.uuid4().hex[:8]
c = httpx.Client(base_url=BASE, timeout=60)


def check(response: httpx.Response) -> dict:  # type: ignore[type-arg]
    if response.status_code >= 400:
        raise SystemExit(f"{response.request.url} -> {response.status_code}: {response.text[:500]}")
    return response.json() if response.content else {}


def env(name: str) -> str:
    for line in open(".env", encoding="utf-8"):  # noqa: SIM115, PTH123
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"{name} missing in .env")


token = check(c.post("/api/v1/auth/register", json={"email": f"obs-{STAMP}@example.com", "password": "Obs-check-" + STAMP * 2,
                                                     "display_name": "Obs", "refresh_token_transport": "body"}))["access_token"]  # fmt: skip
h = {"Authorization": f"Bearer {token}"}
org = check(
    c.post(
        "/api/v1/organizations", json={"name": f"Obs {STAMP}", "slug": f"obs-{STAMP}"}, headers=h
    )
)
workspaces = check(c.get(f"/api/v1/organizations/{org['id']}/workspaces", headers=h))
workspace = (workspaces["results"] if isinstance(workspaces, dict) else workspaces)[0]["id"]
provider = check(c.post(f"/api/v1/organizations/{org['id']}/model-providers", headers=h,
                        json={"name": "Simulated", "kind": "deterministic"}))  # fmt: skip
check(c.post(f"/api/v1/organizations/{org['id']}/models", headers=h,
             json={"provider_id": provider["id"], "alias": "sim-chat", "provider_model": "echo-1",
                   "input_cost_per_million": "1.00", "output_cost_per_million": "2.00"}))  # fmt: skip
check(c.post("/api/v1/agents/defaults", headers=h, params={"workspace_id": workspace}))
execution = check(c.post("/api/v1/agents/executions", headers=h,
                         json={"workspace_id": workspace, "agent": "research", "task": "Summarize our refund policy."}))  # fmt: skip
execution_id = execution["id"]
for _ in range(60):
    detail = check(c.get(f"/api/v1/agents/executions/{execution_id}", headers=h))
    if detail["status"] in {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}:
        break
    time.sleep(1)
print("execution", execution_id, detail["status"], detail.get("error_code") or "")
time.sleep(8)  # batch export interval

trace_id = uuid.UUID(execution_id).hex
traces = (
    httpx.get(f"http://127.0.0.1:8315/api/traces/{trace_id}", timeout=30).json().get("data") or []
)
services = set()
for item in traces:
    names = {key: value["serviceName"] for key, value in item["processes"].items()}
    services |= {(names[span["processID"]], span["operationName"]) for span in item["spans"]}
print("jaeger trace", trace_id, "services:", sorted({s for s, _ in services}))
print(
    "  spans:",
    sorted(op for _, op in services if op.startswith(("agent.", "chat ", "tool ", "retrieve "))),
)

usage = subprocess.run(  # nosec B603
    ["docker", "exec", "nexus-postgres-1", "psql", "-U", "nexus_admin", "-d", "nexus_gateway", "-tAc",
     "SELECT count(*), coalesce(sum(input_tokens + output_tokens), 0) FROM usage_records "
     "WHERE correlation_id = (SELECT correlation_id FROM usage_records ORDER BY created_at DESC LIMIT 1)"],
    capture_output=True, text=True, check=True,
).stdout.strip()  # fmt: skip
print("gateway usage records (latest correlation):", usage)
logs = subprocess.run(
    ["docker", "logs", "nexus-agent-worker-1"], capture_output=True, text=True, check=False
)  # nosec
matching = [line for line in (logs.stdout + logs.stderr).splitlines() if trace_id in line]
print("agent-worker log lines with the trace ID:", len(matching))

auth = base64.b64encode(
    f"{env('NEXUS_LANGFUSE_PUBLIC_KEY')}:{env('NEXUS_LANGFUSE_SECRET_KEY')}".encode()
).decode()
for _ in range(10):
    found = httpx.get(
        "http://127.0.0.1:8312/api/public/v2/observations",
        params={"traceId": trace_id, "limit": 50},
        headers={"Authorization": f"Basic {auth}"},
        timeout=30,
    )
    observations = found.json().get("data") or [] if found.status_code == 200 else []
    if observations:
        print(
            "langfuse observations:", sorted((o.get("type"), o.get("name")) for o in observations)
        )
        print(
            "  sessions:", sorted({o.get("sessionId") for o in observations if o.get("sessionId")})
        )
        break
    time.sleep(3)
else:
    print("langfuse observations not found:", found.status_code, found.text[:200])
metrics = httpx.get(
    "http://127.0.0.1:8314/api/v1/query",
    params={"query": "sum(nexus_llm_requests_total)"},
    timeout=30,
).json()
print("prometheus nexus_llm_requests_total:", json.dumps(metrics["data"]["result"]))
