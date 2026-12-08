"""NexusAI load test (NFR-006). Methodology and results: docs/operations/load-testing.md.

    uvx --from locust==2.48.0 locust -f tests/load/locustfile.py --host http://localhost:8300 \
        --headless -u 50 -r 10 -t 60s --csv results/run-50

One account, organization, and simulated model are created once per run (registration is rate limited); every virtual
user shares the access token. The mix: authenticated control-plane reads, and model calls through the gateway on the
deterministic (simulated) provider, so the gateway's routing, budgets, usage recording, and database work are
measured without a model server's latency.
"""

from __future__ import annotations

import uuid
from typing import Any

from locust import HttpUser, between, events, task

STATE: dict[str, Any] = {}


@events.test_start.add_listener
def setup(environment: Any, **_kwargs: Any) -> None:
    import requests

    stamp = uuid.uuid4().hex[:8]
    session = requests.Session()
    base = environment.host.rstrip("/")
    token = session.post(
        base + "/api/v1/auth/register",
        json={
            "email": f"load-{stamp}@example.com",
            "password": f"Load-test-{stamp}-pw!",
            "display_name": "Load",
            "refresh_token_transport": "body",
        },
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    org = session.post(
        base + "/api/v1/organizations",
        json={"name": f"Load {stamp}", "slug": f"load-{stamp}"},
        headers=headers,
    ).json()
    workspaces = session.get(
        f"{base}/api/v1/organizations/{org['id']}/workspaces", headers=headers
    ).json()
    workspace = (workspaces["results"] if isinstance(workspaces, dict) else workspaces)[0]["id"]
    provider = session.post(
        f"{base}/api/v1/organizations/{org['id']}/model-providers",
        headers=headers,
        json={"name": "Simulated", "kind": "deterministic"},
    ).json()
    session.post(
        f"{base}/api/v1/organizations/{org['id']}/models",
        headers=headers,
        json={"provider_id": provider["id"], "alias": "sim", "provider_model": "echo-1"},
    )
    STATE.update(headers=headers, org=org["id"], workspace=workspace)


class PlatformUser(HttpUser):
    wait_time = between(0.5, 1.5)

    @task(3)
    def list_workspaces(self) -> None:
        self.client.get(
            f"/api/v1/organizations/{STATE['org']}/workspaces",
            headers=STATE["headers"],
            name="GET workspaces (control plane)",
        )

    @task(2)
    def audit_log(self) -> None:
        self.client.get(
            f"/api/v1/organizations/{STATE['org']}/audit-events",
            headers=STATE["headers"],
            name="GET audit events (control plane)",
        )

    @task(2)
    def chat(self) -> None:
        self.client.post(
            "/api/v1/llm/chat/completions",
            headers=STATE["headers"],
            json={
                "workspace_id": STATE["workspace"],
                "model": "sim",
                "max_tokens": 32,
                "messages": [
                    {"role": "user", "content": "Summarize the refund policy in one sentence."}
                ],
            },
            name="POST chat completion (gateway, simulated)",
        )
