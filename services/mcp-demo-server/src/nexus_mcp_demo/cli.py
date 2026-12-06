"""``nexus-mcp-demo``: run the demonstration server over stdio or Streamable HTTP."""

from __future__ import annotations

import argparse
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from nexus_mcp_demo.server import build_server
from nexus_mcp_demo.store import Store


def http_app(store: Store, allowed_hosts: list[str]) -> Starlette:
    server = build_server(store)
    mcp_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=allowed_hosts
        ),
    )

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "up"})

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    return Starlette(routes=[Route("/health", health), Mount("/", app=mcp_app)], lifespan=lifespan)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="nexus-mcp-demo")
    parser.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP bind address (the container image passes 0.0.0.0).",
    )
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--database",
        default=os.environ.get("NEXUS_MCP_DEMO_DATABASE", ":memory:"),
        help="SQLite file for the demo state (default: in memory, reset on restart).",
    )
    args = parser.parse_args(argv)
    store = Store(args.database)
    if args.transport == "stdio":
        build_server(store).run("stdio")
        return
    import uvicorn

    hosts = os.environ.get(
        "NEXUS_MCP_DEMO_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,mcp-demo-server:*"
    )
    uvicorn.run(
        http_app(store, [h.strip() for h in hosts.split(",") if h.strip()]),
        host=args.host,
        port=args.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
