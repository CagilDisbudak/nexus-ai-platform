"""AWS adapters and configuration without AWS credentials (Phase 10 AC1): botocore's Stubber checks every request
against the real API model and returns canned responses."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from opentelemetry.sdk.trace import TracerProvider

from nexus_agents.aws import AgentCoreMemory, AgentCoreRuntime, BedrockAgents

FAKE = {
    "aws_access_key_id": "testing",
    "aws_secret_access_key": "testing",
    "region_name": "us-east-1",
}
RECORD = "mem-" + "0" * 40
ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/nexus_agent-abc123"


def test_agentcore_runtime_invoke_passes_the_trace_context() -> None:
    client = boto3.client("bedrock-agentcore", **FAKE)
    body = json.dumps({"output": "done"}).encode()
    with Stubber(client) as stub:
        stub.add_response(
            "invoke_agent_runtime",
            {
                "runtimeSessionId": "s" * 40,
                "contentType": "application/json",
                "statusCode": 200,
                "response": StreamingBody(io.BytesIO(body), len(body)),
            },
            {
                "agentRuntimeArn": ARN,
                "runtimeSessionId": ANY,
                "payload": json.dumps({"prompt": "hi"}).encode(),
                "contentType": "application/json",
                "accept": "application/json",
                "runtimeUserId": "user-1",
                "traceParent": ANY,
            },
        )
        runtime = AgentCoreRuntime("us-east-1", client)
        with TracerProvider().get_tracer("test").start_as_current_span("caller"):
            result = runtime.invoke(ARN, {"prompt": "hi"}, session_id="exec-1", user_id="user-1")
    assert result == {"session_id": "s" * 40, "result": {"output": "done"}}


def test_agentcore_memory_remember_and_recall() -> None:
    client = boto3.client("bedrock-agentcore", **FAKE)
    with Stubber(client) as stub:
        stub.add_response(
            "create_event",
            {
                "event": {
                    "memoryId": "nexus_memory-abc123",
                    "actorId": "u1",
                    "sessionId": "s1",
                    "eventId": "ev-1",
                    "eventTimestamp": datetime(2026, 12, 7, tzinfo=UTC),
                    "payload": [
                        {"conversational": {"content": {"text": "Prefers EUR"}, "role": "USER"}}
                    ],
                    "branch": {"name": "main"},
                }
            },
            {
                "memoryId": "nexus_memory-abc123",
                "actorId": "u1",
                "sessionId": "s1",
                "eventTimestamp": ANY,
                "payload": [
                    {"conversational": {"content": {"text": "Prefers EUR"}, "role": "USER"}}
                ],
            },
        )
        stub.add_response(
            "retrieve_memory_records",
            {
                "memoryRecordSummaries": [
                    {
                        "memoryRecordId": RECORD,
                        "content": {"text": "Prefers EUR"},
                        "memoryStrategyId": "st",
                        "namespaces": ["/u1"],
                        "createdAt": datetime(2026, 12, 7, tzinfo=UTC),
                        "score": 0.9,
                    }
                ]
            },
            {
                "memoryId": "nexus_memory-abc123",
                "namespace": "/u1",
                "searchCriteria": {"searchQuery": "currency", "topK": 3},
            },
        )
        memory = AgentCoreMemory("us-east-1", "nexus_memory-abc123", client)
        assert memory.remember(actor_id="u1", session_id="s1", text="Prefers EUR") == "ev-1"
        assert memory.recall(namespace="/u1", query="currency", top_k=3) == [
            {"id": RECORD, "text": "Prefers EUR", "score": 0.9}
        ]


class FakeAgentRuntime:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def invoke_agent(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {
            "completion": [
                {"chunk": {"bytes": b"Hello "}},
                {"trace": {}},
                {"chunk": {"bytes": b"world"}},
            ]
        }


def test_bedrock_agents_adapter_joins_streamed_chunks() -> None:
    fake = FakeAgentRuntime()
    agents = BedrockAgents("us-east-1", fake)
    assert (
        agents.invoke(agent_id="A1", alias_id="TSTALIASID", session_id="s1", text="hi")
        == "Hello world"
    )
    assert fake.calls == [
        {"agentId": "A1", "agentAliasId": "TSTALIASID", "sessionId": "s1", "inputText": "hi"}
    ]
