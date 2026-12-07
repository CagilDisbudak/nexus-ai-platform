"""Client of the workflow bridge: Flowable's REST API behind a service token (ADR-0036).

Deployments and process instances carry the workspace ID as Flowable's `tenantId`, so Flowable itself keeps
workspaces apart in addition to the control plane's checks. Only this module talks to the bridge.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from nexus_control.common.exceptions import ProblemError
from nexus_control.config import get_settings

_TIMEOUT = httpx.Timeout(30.0)


class WorkflowsUnavailableError(ProblemError):
    status_code = 503
    default_code = "workflows_unavailable"
    default_detail = "The workflow engine is not available in this deployment."
    title = "Service unavailable"


@dataclass(frozen=True, slots=True)
class Deployment:
    deployment_id: str
    process_definition_id: str


def _variable(name: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"name": name, "type": "boolean", "value": value}
    if isinstance(value, int):
        return {"name": name, "type": "long", "value": value}
    if isinstance(value, float):
        return {"name": name, "type": "double", "value": value}
    if isinstance(value, str):
        return {"name": name, "type": "string", "value": value}
    return {"name": name, "type": "json", "value": value}


class BridgeClient:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise WorkflowsUnavailableError("The workflow engine is unreachable.") from exc
        if response.status_code >= 500 or response.status_code in {401, 403}:
            raise WorkflowsUnavailableError(
                f"The workflow engine refused the request ({response.status_code})."
            )
        return response

    def deploy(self, *, key: str, name: str, bpmn: str, tenant: uuid.UUID) -> Deployment:
        response = self._request(
            "POST",
            "/process-api/repository/deployments",
            data={"tenantId": str(tenant), "deploymentName": name[:200]},
            files={"file": (f"{key}.bpmn20.xml", bpmn.encode(), "application/xml")},
        )
        if response.status_code != 201:
            raise ProblemError(
                f"The workflow engine rejected the process: {response.text[:300]}",
                code="deployment_rejected",
            )
        deployment_id = str(response.json()["id"])
        found = self._request(
            "GET",
            "/process-api/repository/process-definitions",
            params={"deploymentId": deployment_id, "tenantId": str(tenant)},
        ).json()
        definitions = found.get("data") or []
        if len(definitions) != 1:
            raise ProblemError(
                "The deployment did not produce one process.", code="deployment_rejected"
            )
        return Deployment(deployment_id, str(definitions[0]["id"]))

    def start(
        self,
        *,
        process_definition_id: str,
        business_key: str,
        tenant: uuid.UUID,
        variables: dict[str, Any],
    ) -> str:
        # An instance with this business key may exist already (retry after a crash): reuse it.
        existing = self._request(
            "GET",
            "/process-api/runtime/process-instances",
            params={"businessKey": business_key, "tenantId": str(tenant)},
        ).json()
        if existing.get("data"):
            return str(existing["data"][0]["id"])
        history = self._request(
            "GET",
            "/process-api/history/historic-process-instances",
            params={"businessKey": business_key, "tenantId": str(tenant)},
        ).json()
        if history.get("data"):
            return str(history["data"][0]["id"])
        response = self._request(
            "POST",
            "/process-api/runtime/process-instances",
            json={
                "processDefinitionId": process_definition_id,
                "businessKey": business_key,
                # The process definition was deployed with the workspace as its tenant.
                "variables": [_variable(name, value) for name, value in variables.items()],
            },
        )
        if response.status_code != 201:
            raise ProblemError(
                f"The workflow did not start: {response.text[:300]}", code="start_failed"
            )
        return str(response.json()["id"])

    def cancel(self, process_instance_id: str, reason: str) -> None:
        response = self._request(
            "DELETE",
            f"/process-api/runtime/process-instances/{process_instance_id}",
            params={"deleteReason": reason[:200] or "cancelled"},
        )
        if response.status_code not in {204, 404}:
            raise ProblemError(
                f"The workflow was not cancelled: {response.text[:300]}", code="cancel_failed"
            )

    def set_suspended(self, process_instance_id: str, suspended: bool) -> None:
        response = self._request(
            "PUT",
            f"/process-api/runtime/process-instances/{process_instance_id}",
            json={"action": "suspend" if suspended else "activate"},
        )
        if response.status_code not in {200, 409}:
            raise ProblemError(
                f"The workflow state did not change: {response.text[:300]}", code="state_failed"
            )

    def history(self, process_instance_id: str) -> dict[str, Any]:
        """The instance's state, activity history, and final variables."""
        instance = self._request(
            "GET", f"/process-api/history/historic-process-instances/{process_instance_id}"
        )
        if instance.status_code == 404:
            return {"state": "unknown", "activities": [], "variables": {}}
        data = instance.json()
        runtime = self._request(
            "GET", f"/process-api/runtime/process-instances/{process_instance_id}"
        )
        suspended = runtime.status_code == 200 and bool(runtime.json().get("suspended"))
        activities = (
            self._request(
                "GET",
                "/process-api/history/historic-activity-instances",
                params={
                    "processInstanceId": process_instance_id,
                    "size": 1000,
                    "sort": "startTime",
                },
            )
            .json()
            .get("data", [])
        )
        variables = (
            self._request(
                "GET",
                "/process-api/history/historic-variable-instances",
                params={"processInstanceId": process_instance_id, "size": 1000},
            )
            .json()
            .get("data", [])
        )
        if data.get("endTime"):
            state = "cancelled" if data.get("deleteReason") else "completed"
        else:
            state = "suspended" if suspended else "running"
        return {
            "state": state,
            "ended_at": data.get("endTime"),
            "delete_reason": data.get("deleteReason"),
            "activities": [
                {
                    "id": item.get("activityId"),
                    "type": item.get("activityType"),
                    "name": item.get("activityName"),
                    "started_at": item.get("startTime"),
                    "ended_at": item.get("endTime"),
                }
                for item in activities
            ],
            "variables": {
                item["variable"]["name"]: item["variable"].get("value")
                for item in variables
                if isinstance(item.get("variable"), dict)
            },
        }


def bridge() -> BridgeClient:
    settings = get_settings()
    if not settings.workflow_bridge_url:
        raise WorkflowsUnavailableError()
    token = (
        settings.workflow_bridge_token.get_secret_value() if settings.workflow_bridge_token else ""
    )
    return BridgeClient(
        httpx.Client(
            base_url=settings.workflow_bridge_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=_TIMEOUT,
        )
    )
