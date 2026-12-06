"""Chat completions (OpenAI-compatible request and response shapes with a `nexus` extension)."""

from __future__ import annotations

import time
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse

from nexus_gateway.api.deps import authorize, get_state
from nexus_gateway.providers.types import ChatRequest
from nexus_gateway.routing import Requirements, RoutingSpec
from nexus_gateway.schemas import ChatCompletionRequest
from nexus_gateway.service import ChatCall, ChatService, Completion
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/llm", tags=["chat"])


def completion_body(completion: Completion) -> dict[str, Any]:
    result, model = completion.result, completion.model
    message: dict[str, Any] = {"role": "assistant", "content": result.content}
    if result.tool_calls:
        message["tool_calls"] = result.tool_calls
    return {
        "id": f"chatcmpl-{completion.request_id.hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model.alias,
        "choices": [{"index": 0, "message": message, "finish_reason": result.finish_reason}],
        "usage": {
            "prompt_tokens": result.usage.input_tokens,
            "completion_tokens": result.usage.output_tokens,
            "total_tokens": result.usage.total_tokens,
        },
        "nexus": {
            "request_id": str(completion.request_id),
            "reasoning_tokens": result.usage.reasoning_tokens,
            "warnings": result.warnings,
            "model_alias": model.alias,
            "provider_model": model.provider_model,
            "provider_kind": model.provider.kind,
            "provider_name": model.provider.name,
            "simulated": model.provider.kind == "deterministic",
            "usage_estimated": result.usage.estimated,
            "cost": {"amount_usd": f"{completion.cost:.8f}", "basis": model.cost_basis},
            "latency_ms": completion.latency_ms,
            "fallback_from": completion.fallback_from,
            "route": [attempt.as_dict() for attempt in completion.attempts],
        },
    }


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    request: Request,
    body: ChatCompletionRequest,
    x_nexus_workspace: Annotated[str | None, Header()] = None,
) -> JSONResponse | StreamingResponse:
    workspace_id = body.workspace_id
    if workspace_id is None and x_nexus_workspace:
        try:
            workspace_id = uuid.UUID(x_nexus_workspace)
        except ValueError as exc:
            raise ProblemError(
                400, "validation_error", "X-Nexus-Workspace must be a UUID."
            ) from exc
    if workspace_id is None:
        raise ProblemError(
            400,
            "validation_error",
            "workspace_id (body) or X-Nexus-Workspace (header) is required.",
        )
    auth = await authorize(request, "model:invoke", workspace_id=workspace_id)

    wants_tools = bool(body.tools) and body.tool_choice != "none"
    response_format = body.response_format or {}
    call = ChatCall(
        auth=auth,
        request=ChatRequest(
            messages=[message.model_dump(exclude_none=True) for message in body.messages],
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            tools=body.tools,
            tool_choice=body.tool_choice,
            response_format=body.response_format,
            reasoning_effort=body.reasoning_effort,
        ),
        spec=RoutingSpec(
            model=body.model,
            fallbacks=tuple(body.fallbacks),
            strategy=body.routing.strategy,
            local_only=body.routing.local_only,
            approved_only=body.routing.approved_only,
        ),
        requirements=Requirements(
            streaming=body.stream,
            tools=wants_tools,
            structured_output=response_format.get("type") == "json_schema",
        ),
    )
    service = ChatService(get_state(request))
    if body.stream:
        stream = await service.open_stream(call)
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    completion = await service.complete(call)
    return JSONResponse(completion_body(completion), headers={"Cache-Control": "no-store"})
