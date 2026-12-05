"""Deterministic, explicitly simulated provider for development, tests, and failure demonstrations (LLM-012).

Output is a pure function of the model name and the conversation, and is labeled as simulated in every
response. It supports streaming, tool calls (arguments generated from the tool's JSON Schema), structured
output (an instance of the requested JSON Schema), and configurable fault injection used to demonstrate retry,
circuit breaking, and fallback (DEMO-005). It never performs AI inference.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from nexus_gateway.providers.types import (
    ChatRequest,
    ChatResult,
    ContentDelta,
    ErrorKind,
    ProviderError,
    StreamEvent,
    StreamFinished,
    Usage,
)
from nexus_gateway.tokens import count_message_tokens, count_text_tokens

FAULT_ERRORS = {
    "timeout": (ErrorKind.TIMEOUT, "Simulated provider timeout."),
    "rate_limit": (ErrorKind.RATE_LIMITED, "Simulated provider rate limit."),
    "unavailable": (ErrorKind.UNAVAILABLE, "Simulated provider outage."),
    "auth": (ErrorKind.AUTH, "Simulated provider authentication failure."),
}

# Call counters per provider for fault injection (process-local, like the circuit breaker state).
_calls: defaultdict[str, int] = defaultdict(int)


def reset_fault_counters(provider_key: str | None = None) -> None:
    if provider_key is None:
        _calls.clear()
    else:
        _calls.pop(provider_key, None)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def instance_for_schema(schema: dict[str, Any], seed: str, depth: int = 0) -> Any:
    """Deterministically build a value that satisfies a (practical subset of) JSON Schema."""
    if depth > 6:
        return None
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        options = schema["enum"]
        return options[int(_digest(seed), 16) % len(options)]
    for combinator in ("anyOf", "oneOf", "allOf"):
        if schema.get(combinator):
            return instance_for_schema(schema[combinator][0], seed, depth + 1)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "object" or "properties" in schema:
        properties: dict[str, Any] = schema.get("properties", {})
        return {
            name: instance_for_schema(sub, f"{seed}.{name}", depth + 1)
            for name, sub in properties.items()
        }
    if kind == "array":
        count = min(max(int(schema.get("minItems", 1)), 1), 3)
        items = schema.get("items", {})
        return [instance_for_schema(items, f"{seed}[{i}]", depth + 1) for i in range(count)]
    if kind == "string":
        if schema.get("format") == "date-time":
            return "2026-01-01T00:00:00Z"
        if schema.get("format") == "date":
            return "2026-01-01"
        value = f"sample-{_digest(seed)[:8]}"
        minimum = int(schema.get("minLength", 0))
        maximum = int(schema.get("maxLength", 64))
        return value.ljust(minimum, "x")[: max(maximum, minimum)]
    if kind == "integer":
        return int(schema.get("minimum", 1))
    if kind == "number":
        return float(schema.get("minimum", 1.0))
    if kind == "boolean":
        return True
    return None


class DeterministicProvider:
    simulated = True

    def __init__(self, *, provider_key: str, model: str, settings: dict[str, Any]) -> None:
        self.provider_key = provider_key
        self.model = model
        self.settings = settings

    async def _inject_faults(self) -> None:
        latency = int(self.settings.get("latency_ms", 0))
        if latency > 0:
            await asyncio.sleep(latency / 1000)
        _calls[self.provider_key] += 1
        call_number = _calls[self.provider_key]
        mode = self.settings.get("failure_mode", "none")
        count = int(self.settings.get("failure_count", 1))
        failing = (
            mode == "always"
            or (mode == "first_n" and call_number <= count)
            or (mode == "every_nth" and count > 0 and call_number % count == 0)
        )
        if failing:
            kind, message = FAULT_ERRORS.get(
                self.settings.get("failure_error", "unavailable"), FAULT_ERRORS["unavailable"]
            )
            raise ProviderError(
                kind, message, status=503 if kind is ErrorKind.UNAVAILABLE else None
            )

    def _respond(self, request: ChatRequest) -> ChatResult:
        last = request.messages[-1] if request.messages else {"role": "user", "content": ""}
        conversation = json.dumps(request.messages, sort_keys=True, default=str)
        fingerprint = _digest(self.model, conversation)
        prompt_tokens = count_message_tokens(request.messages, request.tools)

        wants_tool = (
            bool(request.tools) and request.tool_choice != "none" and last.get("role") != "tool"
        )
        if wants_tool and request.tools:
            function = request.tools[0].get("function", {})
            arguments = instance_for_schema(function.get("parameters", {}), fingerprint)
            tool_calls = [
                {
                    "id": f"call_{fingerprint[:16]}",
                    "type": "function",
                    "function": {
                        "name": function.get("name", "tool"),
                        "arguments": json.dumps(arguments),
                    },
                }
            ]
            output_tokens = count_text_tokens(json.dumps(tool_calls))
            return ChatResult(
                None, tool_calls, "tool_calls", Usage(prompt_tokens, output_tokens, True)
            )

        response_format = request.response_format or {}
        if response_format.get("type") == "json_schema":
            schema = response_format.get("json_schema", {}).get("schema", {})
            content = json.dumps(instance_for_schema(schema, fingerprint))
        elif response_format.get("type") == "json_object":
            content = json.dumps({"simulated": True, "fingerprint": fingerprint[:12]})
        else:
            text = str(last.get("content") or "")
            snippet = text if len(text) <= 160 else text[:157] + "..."
            content = (
                f"[Simulated] This response comes from the NexusAI deterministic test provider "
                f"(model '{self.model}', fingerprint {fingerprint[:8]}); no AI inference was performed. "
                f'Your last message was: "{snippet}"'
            )
        output_tokens = min(count_text_tokens(content), request.max_tokens)
        return ChatResult(content, None, "stop", Usage(prompt_tokens, output_tokens, True))

    async def complete(self, request: ChatRequest) -> ChatResult:
        await self._inject_faults()
        return self._respond(request)

    async def stream(self, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        await self._inject_faults()
        result = self._respond(request)
        chunk_delay = int(self.settings.get("chunk_delay_ms", 15)) / 1000
        if result.content:
            words = result.content.split(" ")
            for index in range(0, len(words), 3):
                piece = " ".join(words[index : index + 3])
                yield ContentDelta(piece if index == 0 else " " + piece)
                if chunk_delay:
                    await asyncio.sleep(chunk_delay)
        yield StreamFinished(result.finish_reason, result.usage, result.tool_calls)
