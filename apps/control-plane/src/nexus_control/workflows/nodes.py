"""Workflow node types (WF-001, brief §15, ADR-0036).

Every node type declares how it compiles to BPMN (`kind`), its configuration fields (required ones are validated
before publishing), what it reads and produces, its default timeout and retry policy, and the permissions the
person who starts the workflow must hold for it. Work nodes run as Flowable external-worker tasks on the topic
`nexus.<type>`, executed by `workflow-worker` with the starter's delegated permissions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Kind = Literal["start", "end", "task", "condition", "switch", "parallel", "join", "delay", "approval",
               "subworkflow"]  # fmt: skip


@dataclass(frozen=True, slots=True)
class ConfigField:
    name: str
    label: str
    kind: Literal["text", "expression", "number", "boolean", "json", "select", "duration", "id"]
    required: bool = False
    description: str = ""
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NodeType:
    type: str
    label: str
    kind: Kind
    description: str
    config: tuple[ConfigField, ...] = ()
    inputs: str = ""
    outputs: str = ""
    permissions: tuple[str, ...] = ()
    default_timeout_seconds: int = 300
    max_timeout_seconds: int = 3600
    default_retries: int = 0
    # External writes are never retried automatically (DIST-004): their retry policy is fixed at 0.
    external_write: bool = False
    category: str = "Logic"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def topic(self) -> str:
        return f"nexus.{self.type}"


_PROMPT = ConfigField(
    "prompt", "Prompt", "text", True, "Template; {{variable}} placeholders are filled in."
)
_MODEL = ConfigField(
    "model", "Model alias", "text", False, "Omitted: the gateway routes automatically."
)
_OUTPUT = ConfigField(
    "output_variable", "Output variable", "id", True, "Variable that receives the result."
)

NODE_TYPES: dict[str, NodeType] = {
    node.type: node
    for node in (
        NodeType("start", "Start", "start", "Entry point; declares the workflow inputs.", category="Flow",
                 default_timeout_seconds=0),
        NodeType("end", "End", "end", "Finishes the workflow; outputs are read from variables.", category="Flow",
                 default_timeout_seconds=0),
        NodeType("llm", "LLM", "task", "One model call through the LLM gateway.",
                 (_PROMPT, _MODEL, _OUTPUT, ConfigField("max_tokens", "Max tokens", "number")),
                 "variables in the prompt", "text in the output variable", ("model:invoke",),
                 120, 900, 2, category="AI"),
        NodeType("agent", "Agent", "task", "Runs a NexusAI agent (LangGraph) and waits for its result.",
                 (ConfigField("agent", "Agent key", "text", True), _PROMPT, _OUTPUT),
                 "task text", "the agent's final answer", ("agent:execute",), 1800, 3600, 0, category="AI"),
        NodeType("supervisor", "Supervisor", "task",
                 "Runs a supervisor agent that delegates to its sub-agents.",
                 (ConfigField("agent", "Supervisor agent key", "text", True), _PROMPT, _OUTPUT),
                 "task text", "the supervisor's final answer", ("agent:execute",), 1800, 3600, 0,
                 category="AI"),
        NodeType("rag", "RAG", "task", "Answers a question from knowledge bases with citations.",
                 (ConfigField("question", "Question", "text", True),
                  ConfigField("strategy", "Retrieval strategy", "select", options=(
                      "classic", "rerank", "multi_query", "rag_fusion", "hybrid", "self_rag", "corrective",
                      "graph")),
                  ConfigField("mode", "Answer", "select", options=("generative", "extractive")), _OUTPUT),
                 "question text", "answer, citations, status", ("knowledge:query",), 300, 900, 1,
                 category="AI"),
        NodeType("mcp_tool", "MCP Tool", "task",
                 "Calls a tool of a registered MCP server; risk policy and approvals apply as for agents.",
                 (ConfigField("server", "Server key", "text", True), ConfigField("tool", "Tool", "text", True),
                  ConfigField("arguments", "Arguments (JSON with {{variables}})", "json"), _OUTPUT),
                 "tool arguments", "tool result", ("tool:execute_read", "tool:execute_write"), 300, 900, 0,
                 external_write=True,
                 category="Integrations"),
        NodeType("http_request", "HTTP Request", "task",
                 "Calls an HTTPS API (public hosts only; private networks refused).",
                 (ConfigField("method", "Method", "select", True, options=("GET", "POST", "PUT", "PATCH",
                                                                         "DELETE")),
                  ConfigField("url", "URL (https)", "text", True), ConfigField("body", "Body (JSON)", "json"),
                  _OUTPUT),
                 "request", "status, headers, JSON body", ("workflow:execute",), 60, 300, 0,
                 external_write=True, category="Integrations"),
        NodeType("condition", "Condition", "condition", "Branches on a boolean expression.",
                 (ConfigField("expression", "Expression", "expression", True),),
                 "variables", "true / false branch", category="Logic", default_timeout_seconds=30),
        NodeType("switch", "Switch", "switch", "Routes to the first case whose expression is true.",
                 (ConfigField("cases", "Cases ([{id, expression}])", "json", True),
                  ConfigField("default_case", "Default case id", "id")),
                 "variables", "one case branch", category="Logic", default_timeout_seconds=30),
        NodeType("parallel", "Parallel", "parallel", "Runs every outgoing branch at the same time.",
                 category="Logic", default_timeout_seconds=0),
        NodeType("join", "Join", "join", "Waits for every incoming branch.", category="Logic",
                 default_timeout_seconds=0),
        NodeType("human_approval", "Human Approval", "approval",
                 "Asks for a decision in the NexusAI approval center and waits for it.",
                 (ConfigField("title", "Title", "text", True), ConfigField("details", "Details", "text"),
                  ConfigField("risk", "Risk category", "select", options=("internal_write", "external_write",
                                                                          "privileged", "destructive"))),
                 "summary", "decision (approved / rejected) and comment", ("tool:execute_write",), 0,
                 2_592_000, category="People"),
        NodeType("delay", "Delay", "delay", "Waits for a duration (ISO-8601, e.g. PT10M, P1D).",
                 (ConfigField("duration", "Duration", "duration", True),), category="Logic",
                 default_timeout_seconds=0),
        NodeType("transform", "Transform", "task", "Sets variables from expressions.",
                 (ConfigField("assignments", "Assignments ({variable: expression})", "json", True),),
                 "variables", "new variables", category="Logic", default_timeout_seconds=30),
        NodeType("notification", "Notification", "task",
                 "Records a notification for the workspace (shown in the run timeline and audit log).",
                 (ConfigField("message", "Message", "text", True),
                  ConfigField("severity", "Severity", "select", options=("info", "warning", "critical"))),
                 "message", "notification record", category="People", default_timeout_seconds=30),
        NodeType("error_handler", "Error Handler", "task",
                 "Receives failures of the nodes connected to it with an error edge.",
                 (ConfigField("action", "Action", "select", True, options=("record", "compensate", "fail")),),
                 "error code and message", "handled error", category="Flow", default_timeout_seconds=60),
        NodeType("subworkflow", "Subworkflow", "subworkflow", "Runs another published workflow and waits.",
                 (ConfigField("workflow", "Workflow ID", "text", True),), "inputs", "outputs",
                 ("workflow:execute",), 0, category="Flow"),
        NodeType("code_analysis", "Code Analysis", "task",
                 "Reads repository facts (summary, impact, search) from code intelligence.",
                 (ConfigField("repository", "Repository ID", "text", True),
                  ConfigField("operation", "Operation", "select", True, options=("summary", "impact",
                                                                                  "search")),
                  ConfigField("query", "Path, symbol, or search text", "text"), _OUTPUT),
                 "repository", "analysis result", ("repository:read",), 120, 600, 1, category="Code"),
        NodeType("sandbox_execution", "Sandbox Execution", "task",
                 "Runs an allowlisted command (tests, security scan) in an isolated sandbox.",
                 (ConfigField("repository", "Repository ID", "text", True),
                  ConfigField("command", "Command", "select", True, options=("tests", "security_scan")),
                  _OUTPUT),
                 "repository", "command result", ("sandbox:execute",), 600, 900, 0, category="Code"),
        NodeType("evaluation", "Evaluation", "task", "Starts a RAG evaluation run and waits for its summary.",
                 (ConfigField("dataset", "Dataset ID", "text", True),
                  ConfigField("knowledge_bases", "Knowledge base IDs (JSON list)", "json", True),
                  ConfigField("strategies", "Strategies (JSON list)", "json", True), _OUTPUT),
                 "dataset", "evaluation summary", ("evaluation:manage", "knowledge:query"), 3600, 3600, 0,
                 category="AI"),
    )
}  # fmt: skip

WORK_KINDS = {"task", "condition", "switch", "approval"}


def catalog() -> list[dict[str, Any]]:
    """The node library for the editor and the API."""
    return [
        {
            "type": node.type,
            "label": node.label,
            "kind": node.kind,
            "category": node.category,
            "description": node.description,
            "config": [
                {
                    "name": item.name,
                    "label": item.label,
                    "kind": item.kind,
                    "required": item.required,
                    "description": item.description,
                    "options": list(item.options),
                }
                for item in node.config
            ],
            "inputs": node.inputs,
            "outputs": node.outputs,
            "permissions": list(node.permissions),
            "default_timeout_seconds": node.default_timeout_seconds,
            "max_timeout_seconds": node.max_timeout_seconds,
            "default_retries": 0 if node.external_write else node.default_retries,
            "external_write": node.external_write,
        }
        for node in NODE_TYPES.values()
    ]
