"""Client of the knowledge engine's repository snapshot endpoint (ADR-0031), called with the caller's credential."""

from __future__ import annotations

import json
import tempfile
import uuid
from dataclasses import dataclass
from typing import IO, Any

import httpx

from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

_SPOOL_BYTES = 16 * 1024 * 1024
VERSION_HEADER = "x-nexus-version-id"


@dataclass
class Download:
    data: IO[bytes]
    size: int
    version_id: uuid.UUID | None

    def close(self) -> None:
        self.data.close()


def _relay(response: httpx.Response, body: bytes) -> ProblemError:
    """Relay the knowledge engine's decision (401/403/404/409) or report an upstream failure."""
    payload: dict[str, Any] = {}
    try:
        parsed = json.loads(body or b"{}")
        payload = parsed if isinstance(parsed, dict) else {}
    except ValueError:
        payload = {}
    status = response.status_code
    code = str(payload.get("code", "knowledge_error"))[:64]
    detail = str(payload.get("detail", "The knowledge engine refused the request."))[:500]
    if status == 404:
        return ProblemError(404, "not_found", "Repository or version not found.")
    if status in (401, 403, 409):
        headers = {"WWW-Authenticate": 'Bearer realm="nexus"'} if status == 401 else None
        return ProblemError(status, code, detail, headers=headers)
    return ProblemError(
        502, "knowledge_error", f"The knowledge engine returned {status} for the snapshot."
    )


class KnowledgeClient:
    def __init__(self, client: httpx.AsyncClient, *, base_url: str, max_bytes: int) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        self._max_bytes = max_bytes

    async def fetch_archive(
        self, credential: str, *, repository_id: uuid.UUID, version_id: uuid.UUID | None
    ) -> Download:
        """Download the snapshot (tar.gz) into a spooled temporary file, refusing more than the size limit."""
        url = f"{self._base}/api/v1/knowledge/repositories/{repository_id}/archive"
        params = {"version_id": str(version_id)} if version_id else {}
        headers = {
            "Authorization": f"Bearer {credential}",
            "X-Request-ID": get_request_context().correlation_id,
        }
        spool: IO[bytes] = tempfile.SpooledTemporaryFile(max_size=_SPOOL_BYTES)  # noqa: SIM115
        size = 0
        try:
            async with self._client.stream(
                "GET", url, params=params, headers=headers, timeout=120.0
            ) as response:
                if response.status_code != 200:
                    body = b""
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) > 65_536:
                            break
                    raise _relay(response, body)
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > self._max_bytes:
                    raise ProblemError(
                        413, "snapshot_too_large", "The repository snapshot is too large."
                    )
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > self._max_bytes:
                        raise ProblemError(
                            413, "snapshot_too_large", "The repository snapshot is too large."
                        )
                    spool.write(chunk)
                reported = response.headers.get(VERSION_HEADER, "")
        except httpx.HTTPError as exc:
            spool.close()
            raise ProblemError(
                503, "knowledge_unavailable", "The knowledge engine is unavailable."
            ) from exc
        except ProblemError:
            spool.close()
            raise
        spool.seek(0)
        try:
            reported_version = uuid.UUID(reported) if reported else version_id
        except ValueError:
            reported_version = version_id
        return Download(data=spool, size=size, version_id=reported_version)
