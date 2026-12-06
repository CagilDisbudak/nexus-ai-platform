"""Connections to MCP servers and the two operations the hub needs from them: discovery and tool calls.

HTTP servers are reached with the official SDK's Streamable HTTP transport after an SSRF check on every
connection; redirects to another origin are never followed (SDK rule). stdio servers are launched only from the
operator allowlist, with the SDK's minimal inherited environment (no hub secrets) plus the workspace partition.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation, TextContent

from nexus_hub import __version__
from nexus_hub.config import Settings
from nexus_hub.outbound import ensure_destination_allowed
from nexus_service.errors import ProblemError

WORKSPACE_HEADER = "X-NexusAI-Workspace-Id"
_CLIENT_INFO = Implementation(name="nexusai-mcp-hub", version=__version__)


@dataclass(frozen=True, slots=True)
class Endpoint:
    transport: str
    workspace_id: uuid.UUID
    timeout_seconds: float
    url: str | None = None
    stdio_server: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DiscoveredTool:
    name: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Discovery:
    server_info: dict[str, Any]
    tools: list[DiscoveredTool]
    resources_count: int
    prompts_count: int


@dataclass(frozen=True, slots=True)
class CallOutcome:
    is_error: bool
    text: str
    structured: Any
    output_bytes: int
    truncated: bool
    duration_ms: int


class Connector(Protocol):
    def connect(self, endpoint: Endpoint) -> AbstractAsyncContextManager[Client]: ...


class McpConnector:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @asynccontextmanager
    async def connect(self, endpoint: Endpoint) -> AsyncIterator[Client]:
        if endpoint.transport == "streamable_http":
            url = endpoint.url or ""
            await ensure_destination_allowed(
                url,
                allow_private=self._settings.allow_private_networks,
                allow_loopback=self._settings.allow_loopback,
            )
            headers = {**endpoint.headers, WORKSPACE_HEADER: str(endpoint.workspace_id)}
            async with (
                httpx2.AsyncClient(
                    headers=headers,
                    timeout=httpx2.Timeout(endpoint.timeout_seconds),
                    follow_redirects=False,
                ) as http,
                Client(
                    streamable_http_client(url, http_client=http),
                    read_timeout_seconds=endpoint.timeout_seconds,
                    client_info=_CLIENT_INFO,
                    cache=None,
                ) as client,
            ):
                yield client
            return
        spec = self._settings.stdio_servers.get(endpoint.stdio_server or "")
        if spec is None:
            raise ProblemError(
                409, "stdio_server_unavailable", "This stdio server is not allowed by the operator."
            )
        params = StdioServerParameters(
            command=spec.command,
            args=list(spec.args),
            env={"NEXUS_MCP_DEMO_PARTITION": str(endpoint.workspace_id)},
        )
        async with Client(
            params,
            read_timeout_seconds=endpoint.timeout_seconds,
            client_info=_CLIENT_INFO,
            cache=None,
        ) as client:
            yield client


def _dump(model: Any) -> dict[str, Any]:
    if model is None:
        return {}
    data: dict[str, Any] = model.model_dump(mode="json", by_alias=True, exclude_none=True)
    return data


async def discover(client: Client) -> Discovery:
    tools: list[DiscoveredTool] = []
    cursor: str | None = None
    while True:
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            tools.append(
                DiscoveredTool(
                    name=tool.name,
                    title=tool.title,
                    description=tool.description or "",
                    input_schema=dict(tool.input_schema),
                    annotations=_dump(tool.annotations),
                )
            )
        cursor = page.next_cursor
        if not cursor or len(tools) >= 500:
            break
    capabilities = client.server_capabilities
    resources = len((await client.list_resources()).resources) if capabilities.resources else 0
    prompts = len((await client.list_prompts()).prompts) if capabilities.prompts else 0
    info = client.server_info
    return Discovery(
        server_info={
            "name": info.name if info else None,
            "version": info.version if info else None,
            "protocol_version": client.protocol_version,
        },
        tools=tools,
        resources_count=resources,
        prompts_count=prompts,
    )


async def call(
    client: Client, tool: str, arguments: dict[str, Any], *, max_output_bytes: int
) -> CallOutcome:
    started = time.monotonic()
    result = await client.call_tool(tool, arguments)
    duration = int((time.monotonic() - started) * 1000)
    texts = [block.text for block in result.content if isinstance(block, TextContent)]
    other = [block.type for block in result.content if not isinstance(block, TextContent)]
    text = "\n".join(texts)
    if other:
        text += (
            "\n" if text else ""
        ) + f"[{len(other)} non-text content block(s) omitted: {', '.join(other)}]"
    structured = result.structured_content
    encoded = text.encode("utf-8")
    structured_size = (
        len(json.dumps(structured, default=str).encode("utf-8")) if structured is not None else 0
    )
    size = len(encoded) + structured_size
    truncated = False
    if len(encoded) > max_output_bytes:
        text = encoded[:max_output_bytes].decode("utf-8", errors="ignore")
        truncated = True
    if structured_size > max_output_bytes:
        structured = None
        truncated = True
    return CallOutcome(
        is_error=bool(result.is_error),
        text=text,
        structured=structured,
        output_bytes=size,
        truncated=truncated,
        duration_ms=duration,
    )
