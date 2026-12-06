"""The service desk MCP server: tools in every NexusAI risk category, a resource, and a prompt.

Tool annotations follow the MCP specification. NexusAI treats them as untrusted hints: the hub suggests a risk
category from them, and an administrator confirms it before a tool can be used.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from nexus_mcp_demo.store import PRIORITIES, STATUSES, NotFoundError, Store

PARTITION_HEADER = "x-nexusai-workspace-id"
_PARTITION = re.compile(r"^[A-Za-z0-9-]{1,64}$")

TicketId = Annotated[str, Field(pattern=r"^SD-\d{4}$", description="Ticket ID such as SD-1001.")]

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
INTERNAL_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, open_world_hint=False
)
EXTERNAL_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)
DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

RUNBOOK = """# Service desk runbook

1. Search for existing tickets before acting.
2. Comment on the ticket with what you found.
3. Customer notifications leave the company: they require an approver.
4. Tickets are never deleted; close them with a resolution instead.
"""


def partition_of(ctx: Context[Any, Any] | None) -> str:
    """The workspace partition: the hub's header over HTTP, the environment over stdio, else `default`."""
    headers = ctx.headers if ctx is not None else None
    value = (headers or {}).get(PARTITION_HEADER) or os.environ.get(
        "NEXUS_MCP_DEMO_PARTITION", "default"
    )
    if not _PARTITION.match(value):
        raise ValueError("Invalid workspace partition.")
    return value


def build_server(store: Store) -> MCPServer[Any]:
    server: MCPServer[Any] = MCPServer(
        name="nexusai-service-desk",
        title="NexusAI service desk (demo)",
        description="A credential-free demonstration service desk for NexusAI.",
        version="1.0.0",
        instructions="Demo service desk. Data is synthetic and partitioned per NexusAI workspace.",
    )

    @server.tool(annotations=READ_ONLY)
    def search_tickets(
        ctx: Context[Any, Any],
        query: Annotated[
            str,
            Field(max_length=200, description="Text to find in title, description, or customer."),
        ] = "",
        status: Annotated[
            str | None, Field(description="open, in_progress, resolved, or closed.")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> dict[str, Any]:
        """Search service desk tickets."""
        tickets = store.search(partition_of(ctx), query, status, limit)
        return {"tickets": [t.as_dict() for t in tickets], "count": len(tickets)}

    @server.tool(annotations=READ_ONLY)
    def get_ticket(ctx: Context[Any, Any], ticket_id: TicketId) -> dict[str, Any]:
        """Read one ticket with its comments."""
        ticket, comments = _lookup(lambda: store.get(partition_of(ctx), ticket_id))
        return {"ticket": ticket.as_dict(), "comments": comments}

    @server.tool(annotations=READ_ONLY)
    def list_notifications(ctx: Context[Any, Any]) -> dict[str, Any]:
        """List customer notifications sent from this service desk."""
        return {"notifications": store.notifications(partition_of(ctx))}

    @server.tool(annotations=INTERNAL_WRITE)
    def add_comment(
        ctx: Context[Any, Any],
        ticket_id: TicketId,
        comment: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict[str, Any]:
        """Add an internal comment to a ticket."""
        _lookup(lambda: store.add_comment(partition_of(ctx), ticket_id, comment))
        return {"ticket_id": ticket_id, "commented": True}

    @server.tool(annotations=INTERNAL_WRITE)
    def update_status(
        ctx: Context[Any, Any],
        ticket_id: TicketId,
        status: Annotated[str, Field(description=f"One of: {', '.join(STATUSES)}.")],
    ) -> dict[str, Any]:
        """Change a ticket's status."""
        ticket = _lookup(lambda: store.set_status(partition_of(ctx), ticket_id, status))
        return {"ticket": ticket.as_dict()}

    @server.tool(annotations=EXTERNAL_WRITE)
    def notify_customer(
        ctx: Context[Any, Any],
        ticket_id: TicketId,
        message: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict[str, Any]:
        """Send a message to the ticket's customer (leaves the company; demo: recorded, not emailed)."""
        notification = _lookup(lambda: store.notify(partition_of(ctx), ticket_id, message))
        return {"sent": True, "notification": notification}

    @server.tool(annotations=DESTRUCTIVE)
    def delete_ticket(ctx: Context[Any, Any], ticket_id: TicketId) -> dict[str, Any]:
        """Permanently delete a ticket and its comments."""
        _lookup(lambda: store.delete(partition_of(ctx), ticket_id))
        return {"ticket_id": ticket_id, "deleted": True}

    # --- demo code hosting (a stand-in for GitHub; PRs are stored, nothing leaves the server) ------------------

    @server.tool(annotations=EXTERNAL_WRITE)
    def create_pull_request(
        ctx: Context[Any, Any],
        repository: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")],
        branch: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")],
        title: Annotated[str, Field(min_length=1, max_length=200)],
        patch: Annotated[
            str, Field(min_length=1, max_length=500_000, description="Unified diff (git format).")
        ],
        body: Annotated[str, Field(max_length=20_000)] = "",
        base: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")] = "main",
    ) -> dict[str, Any]:
        """Open a pull request on the demo code host (one per branch; repeating returns the existing one)."""
        if "\n+++ b/" not in "\n" + patch:
            raise ValueError("The patch must be a unified diff with at least one changed file.")
        pull, created = store.create_pull_request(
            partition_of(ctx), repository, base, branch, title, body, patch
        )
        pull.pop("patch", None)
        return {"created": created, "pull_request": pull}

    @server.tool(annotations=READ_ONLY)
    def list_pull_requests(
        ctx: Context[Any, Any],
        repository: Annotated[str | None, Field(max_length=64)] = None,
    ) -> dict[str, Any]:
        """List pull requests on the demo code host."""
        return {"pull_requests": store.pull_requests(partition_of(ctx), repository)}

    @server.tool(annotations=READ_ONLY)
    def get_pull_request(
        ctx: Context[Any, Any], number: Annotated[int, Field(ge=1)]
    ) -> dict[str, Any]:
        """Read one pull request including its patch."""
        return {"pull_request": _lookup(lambda: store.pull_request(partition_of(ctx), number))}

    @server.resource(
        "servicedesk://runbook", name="runbook", description="How the service desk works."
    )
    def runbook() -> str:
        return RUNBOOK

    @server.prompt(name="triage_ticket", description="Triage a ticket by priority and next step.")
    def triage_ticket(ticket_id: str) -> str:
        return f"Read ticket {ticket_id}, classify its urgency ({', '.join(PRIORITIES)}), and propose the next step."

    return server


def _lookup[T](action: Callable[[], T]) -> T:
    """Unknown tickets become tool errors the caller can read."""
    try:
        return action()
    except NotFoundError as exc:
        raise ValueError(str(exc)) from exc
