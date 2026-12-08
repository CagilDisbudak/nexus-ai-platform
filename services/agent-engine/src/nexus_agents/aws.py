"""Optional AWS agent integrations (AWS-003, AWS-004, ADR-0043). None of them runs unless configured.

- `AgentCoreRuntime`: invokes an agent deployed to Amazon Bedrock AgentCore Runtime (for example a LangGraph agent
  packaged with the AgentCore SDK). The W3C `traceparent` of the current span is passed on, so AgentCore's own
  observability joins the NexusAI trace (OBS-006).
- `AgentCoreMemory`: stores conversation events and retrieves long-term memory records; the shape mirrors NexusAI's
  memory operations (remember / recall) so it can back them where AgentCore is the chosen store.
- `BedrockAgents`: invokes a Bedrock Agent (agent ID + alias). It is a separate adapter, not part of the LangGraph
  engine and not AgentCore (AWS-003).

All clients use the AWS default credential chain (IAM role); NexusAI stores no AWS keys. Calls are blocking (boto3);
callers run them in a thread. Verification status: unit-tested with stubbed AWS responses; **not tested against AWS**.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from opentelemetry.propagate import inject


def _client(service: str, region: str, client: Any | None) -> Any:
    if client is not None:
        return client
    import boto3

    return boto3.client(service, region_name=region)


def _trace_headers() -> dict[str, str]:
    carrier: dict[str, str] = {}
    inject(carrier)
    return carrier


@dataclass
class AgentCoreRuntime:
    region: str
    client: Any | None = None

    def __post_init__(self) -> None:
        self.client = _client("bedrock-agentcore", self.region, self.client)

    def invoke(
        self,
        runtime_arn: str,
        payload: dict[str, Any],
        *,
        session_id: str,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        if len(session_id) < 33:
            # AgentCore requires session IDs of at least 33 characters.
            session_id = f"{session_id}-{uuid.uuid5(uuid.NAMESPACE_URL, session_id).hex}"
        arguments: dict[str, Any] = {
            "agentRuntimeArn": runtime_arn,
            "runtimeSessionId": session_id,
            "payload": json.dumps(payload).encode(),
            "contentType": "application/json",
            "accept": "application/json",
        }
        if user_id:
            arguments["runtimeUserId"] = user_id
        traceparent = _trace_headers().get("traceparent")
        if traceparent:
            arguments["traceParent"] = traceparent
        response = self.client.invoke_agent_runtime(**arguments)  # type: ignore[union-attr]
        body = response["response"].read()
        try:
            result: dict[str, Any] = json.loads(body)
        except ValueError:
            result = {"output": body.decode(errors="replace")}
        return {"session_id": response.get("runtimeSessionId", session_id), "result": result}


@dataclass
class AgentCoreMemory:
    region: str
    memory_id: str
    client: Any | None = None

    def __post_init__(self) -> None:
        self.client = _client("bedrock-agentcore", self.region, self.client)

    def remember(self, *, actor_id: str, session_id: str, text: str, role: str = "USER") -> str:
        response = self.client.create_event(  # type: ignore[union-attr]
            memoryId=self.memory_id,
            actorId=actor_id,
            sessionId=session_id,
            eventTimestamp=datetime.now(UTC),
            payload=[{"conversational": {"content": {"text": text}, "role": role}}],
        )
        return str(response["event"]["eventId"])

    def recall(self, *, namespace: str, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        response = self.client.retrieve_memory_records(  # type: ignore[union-attr]
            memoryId=self.memory_id,
            namespace=namespace,
            searchCriteria={"searchQuery": query, "topK": top_k},
        )
        return [
            {
                "id": item.get("memoryRecordId"),
                "text": (item.get("content") or {}).get("text", ""),
                "score": item.get("score"),
            }
            for item in response.get("memoryRecordSummaries", [])
        ]


@dataclass
class BedrockAgents:
    region: str
    client: Any | None = None

    def __post_init__(self) -> None:
        self.client = _client("bedrock-agent-runtime", self.region, self.client)

    def invoke(self, *, agent_id: str, alias_id: str, session_id: str, text: str) -> str:
        response = self.client.invoke_agent(  # type: ignore[union-attr]
            agentId=agent_id, agentAliasId=alias_id, sessionId=session_id, inputText=text
        )
        parts: list[str] = []
        for event in response["completion"]:
            chunk = event.get("chunk")
            if chunk and chunk.get("bytes"):
                parts.append(chunk["bytes"].decode())
        return "".join(parts)
