"""HTTP clients of the workflow worker: Flowable (external jobs, messages), the control plane's internal API, and
the platform services the nodes call with the run's delegation token."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from nexus_service.context import get_request_context


class ServiceError(Exception):
    """A dependency answered with a problem; `retryable` says whether trying again can help."""

    def __init__(
        self, status: int, code: str, detail: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(f"{code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.extra = extra or {}

    @property
    def retryable(self) -> bool:
        return self.status in {0, 429, 502, 503, 504}


def _problem(response: httpx.Response) -> ServiceError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    return ServiceError(
        response.status_code,
        str(body.get("code") or f"http_{response.status_code}"),
        str(body.get("detail") or body.get("message") or response.text[:300]),
        body,
    )


async def _send(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
    headers = {**kwargs.pop("headers", {}), "X-Request-ID": get_request_context().correlation_id}
    try:
        return await client.request(method, url, headers=headers, **kwargs)
    except httpx.TimeoutException as exc:
        raise ServiceError(504, "timeout", f"{url} did not answer in time.") from exc
    except httpx.HTTPError as exc:
        raise ServiceError(
            0, "unreachable", f"{url} is unreachable: {type(exc).__name__}."
        ) from exc


@dataclass(frozen=True, slots=True)
class ExternalJob:
    id: str
    topic: str
    process_instance_id: str
    element_id: str
    execution_id: str
    retries: int
    variables: dict[str, Any]


def _job(data: dict[str, Any], topic: str) -> ExternalJob:
    variables = {
        str(item.get("name")): item.get("value")
        for item in data.get("variables") or []
        if isinstance(item, dict) and item.get("name")
    }
    return ExternalJob(
        id=str(data["id"]),
        topic=topic,
        process_instance_id=str(data.get("processInstanceId") or ""),
        element_id=str(data.get("elementId") or ""),
        execution_id=str(data.get("executionId") or ""),
        retries=int(data.get("retries") or 0),
        variables=variables,
    )


def flowable_variables(values: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for name, value in values.items():
        if isinstance(value, bool):
            kind = "boolean"
        elif isinstance(value, int):
            kind = "long"
        elif isinstance(value, float):
            kind = "double"
        elif isinstance(value, str):
            kind = "string"
        else:
            kind = "json"
        result.append({"name": name, "type": kind, "value": value})
    return result


class Flowable:
    def __init__(
        self, client: httpx.AsyncClient, *, base_url: str, token: str, worker_id: str
    ) -> None:
        self._client = client
        self._url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._worker = worker_id

    async def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        response = await _send(
            self._client, method, self._url + path, headers=self._headers, **kwargs
        )
        if response.status_code >= 400:
            raise _problem(response)
        return response

    async def acquire(self, topic: str, *, count: int, lock_seconds: int) -> list[ExternalJob]:
        response = await self._call(
            "POST",
            "/external-job-api/acquire/jobs",
            json={
                "topic": topic,
                "lockDuration": f"PT{max(lock_seconds, 30)}S",
                "numberOfTasks": count,
                "workerId": self._worker,
            },
        )
        return [_job(item, topic) for item in response.json()]

    async def complete(self, job_id: str, variables: dict[str, Any]) -> None:
        await self._call(
            "POST",
            f"/external-job-api/acquire/jobs/{job_id}/complete",
            json={"workerId": self._worker, "variables": flowable_variables(variables)},
        )

    async def fail(self, job_id: str, *, message: str, retries: int, retry_seconds: int) -> None:
        await self._call(
            "POST",
            f"/external-job-api/acquire/jobs/{job_id}/fail",
            json={
                "workerId": self._worker,
                "errorMessage": message[:255],
                "retries": max(retries, 0),
                "retryTimeout": f"PT{max(retry_seconds, 1)}S",
            },
        )

    async def bpmn_error(self, job_id: str, *, code: str, variables: dict[str, Any]) -> None:
        await self._call(
            "POST",
            f"/external-job-api/acquire/jobs/{job_id}/bpmnError",
            json={
                "workerId": self._worker,
                "errorCode": code,
                "variables": flowable_variables(variables),
            },
        )

    async def correlate(
        self, process_instance_id: str, message: str, variables: dict[str, Any]
    ) -> bool:
        """Deliver a message to the execution waiting for it; False when nothing is waiting (yet)."""
        found = await self._call(
            "GET",
            "/process-api/runtime/executions",
            params={
                "processInstanceId": process_instance_id,
                "messageEventSubscriptionName": message,
            },
        )
        executions = found.json().get("data") or []
        if not executions:
            return False
        await self._call(
            "PUT",
            f"/process-api/runtime/executions/{executions[0]['id']}",
            json={
                "action": "messageEventReceived",
                "messageName": message,
                "variables": flowable_variables(variables),
            },
        )
        return True

    async def instance_active(self, process_instance_id: str) -> bool:
        response = await _send(
            self._client,
            "GET",
            f"{self._url}/process-api/runtime/process-instances/{process_instance_id}",
            headers=self._headers,
        )
        return response.status_code == 200


class ControlPlane:
    """The control plane's internal API for the workflow worker (service token)."""

    def __init__(self, client: httpx.AsyncClient, *, base_url: str, token: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}

    async def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = await _send(
            self._client, method, self._url + path, headers=self._headers, **kwargs
        )
        if response.status_code >= 400:
            raise _problem(response)
        body: dict[str, Any] = response.json()
        return body

    async def run(self, run_id: uuid.UUID) -> dict[str, Any]:
        return await self._json("GET", f"/internal/v1/workflow-runs/{run_id}")

    async def delegation(self, run_id: uuid.UUID) -> str:
        return str(
            (await self._json("POST", f"/internal/v1/workflow-runs/{run_id}/delegation"))["token"]
        )

    async def report(self, run_id: uuid.UUID, kind: str, details: dict[str, Any]) -> dict[str, Any]:
        return await self._json(
            "POST",
            f"/internal/v1/workflow-runs/{run_id}/report",
            json={"kind": kind, "details": details},
        )

    async def request_approval(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._json("POST", "/internal/v1/approvals", json=payload)

    async def approval(self, approval_id: uuid.UUID) -> dict[str, Any]:
        return await self._json("GET", f"/internal/v1/approvals/{approval_id}")

    async def cancel_approval(self, approval_id: uuid.UUID, reason: str) -> None:
        await self._json(
            "POST", f"/internal/v1/approvals/{approval_id}/cancel", json={"reason": reason}
        )


class Services:
    """Platform APIs called with a run's delegation token (the starter's permissions apply)."""

    def __init__(self, client: httpx.AsyncClient, urls: dict[str, str]) -> None:
        self._client = client
        self._urls = {name: url.rstrip("/") for name, url in urls.items()}

    async def call(
        self,
        service: str,
        method: str,
        path: str,
        token: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        response = await _send(
            self._client,
            method,
            self._urls[service] + path,
            headers={"Authorization": f"Bearer {token}", **(headers or {})},
            json=json,
            params=params,
            timeout=timeout,
        )
        if response.status_code >= 400:
            raise _problem(response)
        if response.status_code == 204 or not response.content:
            return {}
        body = response.json()
        return body if isinstance(body, dict) else {"items": body}
