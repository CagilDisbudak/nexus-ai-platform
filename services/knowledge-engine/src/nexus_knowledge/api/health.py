"""Liveness and readiness probes."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from nexus_knowledge import __version__
from nexus_knowledge.api.deps import get_state

router = APIRouter(include_in_schema=False)


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/health/ready")
async def ready(request: Request) -> JSONResponse:
    import anyio

    state = get_state(request)
    checks: dict[str, str] = {}
    try:
        async with state.sessions() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        checks["database"] = f"error: {type(exc).__name__}"
    try:
        await anyio.to_thread.run_sync(state.index.count_collections)
        checks["qdrant"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["qdrant"] = f"error: {type(exc).__name__}"
    healthy = all(value == "ok" for value in checks.values())
    # The derived indexes of the enterprise profile are reported but do not make the service unready:
    # without them only the hybrid and GraphRAG strategies stop, and ingestion retries until they return.
    for name, searcher in (("elasticsearch", state.lexical), ("neo4j", state.graph)):
        ping = getattr(searcher, "ping", None)
        if ping is not None:
            checks[name] = "ok" if await ping() else "error: unavailable"
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status_code=200 if healthy else 503,
    )
