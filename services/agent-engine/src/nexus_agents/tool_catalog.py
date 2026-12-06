"""Built-in tools: names, schemas, required permissions, and whether they have side effects (ADR-0023).

Each tool call is authorized twice: the tool must be in the agent version's tool list (skills can never add
tools), and the delegating principal must currently hold the tool's permissions in the workspace. Tools with
side effects are recorded before they run and are never repeated when an execution resumes. External tools
arrive through the MCP hub in Phase 5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    permissions: frozenset[str]
    side_effect: bool

    def openai_schema(
        self, *, enum_overrides: dict[str, list[str]] | None = None
    ) -> dict[str, Any]:
        parameters = {**self.parameters, "properties": dict(self.parameters["properties"])}
        for field, values in (enum_overrides or {}).items():
            parameters["properties"][field] = {**parameters["properties"][field], "enum": values}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": parameters,
            },
        }


TOOLS: dict[str, ToolSpec] = {
    "knowledge_search": ToolSpec(
        name="knowledge_search",
        description=(
            "Search the workspace's knowledge bases and return the most relevant passages with citation numbers, "
            "document titles, versions, and sections. Use it before answering factual questions."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "What to look for, as a question or keywords.",
                },
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "description": "Passages to return.",
                },
            },
            "required": ["query"],
        },
        permissions=frozenset({"knowledge:query"}),
        side_effect=False,
    ),
    "delegate_to_agent": ToolSpec(
        name="delegate_to_agent",
        description=(
            "Give a focused sub-task to another agent and receive its final answer. Several delegations in one "
            "turn run in parallel."
        ),
        parameters={
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": "Key of the agent to delegate to."},
                "task": {
                    "type": "string",
                    "description": "A self-contained description of the sub-task.",
                },
            },
            "required": ["agent", "task"],
        },
        permissions=frozenset({"agent:execute"}),
        side_effect=True,
    ),
    "recall_memory": ToolSpec(
        name="recall_memory",
        description="Search approved long-term memory (preferences, insights, summaries) of this workspace.",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Keywords to look for."}},
            "required": ["query"],
        },
        permissions=frozenset({"memory:read"}),
        side_effect=False,
    ),
    "propose_memory": ToolSpec(
        name="propose_memory",
        description=(
            "Propose a durable insight, preference, or summary for long-term memory. A person must approve it "
            "before any agent can recall it. Never include personal data or confidential tool output."
        ),
        parameters={
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The insight, at most a few sentences.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["preference", "insight", "summary", "knowledge"],
                },
            },
            "required": ["content", "kind"],
        },
        permissions=frozenset({"agent:execute"}),
        side_effect=True,
    ),
    "create_report": ToolSpec(
        name="create_report",
        description="Save a Markdown report as an artifact of this execution.",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Report title."},
                "content": {"type": "string", "description": "Report body in Markdown."},
            },
            "required": ["title", "content"],
        },
        permissions=frozenset({"agent:execute"}),
        side_effect=True,
    ),
}

# Every execution calls models through the LLM gateway.
BASE_PERMISSIONS = frozenset({"model:invoke"})


def required_permissions(tool_names: list[str]) -> frozenset[str]:
    needed = set(BASE_PERMISSIONS)
    for name in tool_names:
        needed |= TOOLS[name].permissions
    return frozenset(needed)
