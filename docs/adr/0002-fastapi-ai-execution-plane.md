# ADR-0002: FastAPI for the AI execution, knowledge, and integration services

- Status: Accepted
- Date: 2026-12-05

## Context

AI execution is I/O-bound and long-running: streaming model responses, waiting on tools, fanning out
parallel agent branches, and pushing progress to browsers. LangGraph, LangChain, LiteLLM, the MCP SDK,
Qdrant, and Langfuse all provide first-class `asyncio` clients.

## Decision

Build the LLM gateway, agent engine, knowledge engine, and MCP hub as **FastAPI** services using Pydantic
models for request/response contracts, `asyncio` for I/O, and SSE (`text/event-stream`) for server-to-client
streams. Services validate control-plane JWTs locally against JWKS and request authorization decisions from
the control plane. Background work that must survive restarts runs in Celery workers (knowledge) or in
LangGraph workers with persisted checkpoints (agents), not in request handlers.

## Alternatives

- **Django (ASGI) for AI execution:** async support exists but the ORM and much of the ecosystem remain
  synchronous; mixing long-lived streams with the control plane's request pool couples failure domains.
- **Flask:** simple, but lacks native async and typed request validation; the brief lists Flask, but no
  responsibility requires it, so it is not used unless a later integration needs it (for example a legacy
  sample service in `examples/`).
- **gRPC services:** efficient, but browsers need HTTP/SSE anyway and the team benefits from OpenAPI.

## Consequences

- Async end-to-end I/O with typed contracts and generated OpenAPI per service.
- AI workloads scale independently of the control plane.

## Trade-offs

- Service-to-service authorization adds a network hop; mitigated by short-TTL decision caching with a
  documented revocation delay.
- Two web frameworks to maintain (see ADR-0001).

## Current implementation status

Planned. The first FastAPI service (`llm-gateway`) ships in Phase 2.
