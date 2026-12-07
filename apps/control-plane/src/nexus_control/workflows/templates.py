"""Workflow templates (BPM-002): starting points that compile to BPMN like any other workflow.

Each template is a graph with placeholders the user fills in after creating a workflow from it (agent keys,
knowledge bases, repositories, MCP servers). They are validated by the tests, so every template can be published
once its required configuration is set.
"""

from __future__ import annotations

from typing import Any


def _node(
    node_id: str, node_type: str, label: str, x: int, y: int, **config: Any
) -> dict[str, Any]:
    return {
        "id": node_id,
        "type": node_type,
        "label": label,
        "config": config,
        "position": {"x": x, "y": y},
    }


def _edge(source: str, target: str, kind: str = "next", case: str | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {
        "id": f"{source}__{target}",
        "source": source,
        "target": target,
        "kind": kind,
    }
    if case is not None:
        edge["case"] = case
    return edge


TEMPLATES: dict[str, dict[str, Any]] = {
    "agentic_sdlc_approval": {
        "name": "Agentic SDLC approval",
        "description": "An agent implements a change request; a reviewer approves before the pull request is opened.",
        "graph": {
            "inputs": [{"name": "requirement"}, {"name": "repository_id"}],
            "outputs": [{"name": "report"}],
            "nodes": [
                _node("start", "start", "Change request", 0, 0),
                _node("implement", "agent", "Implement in a sandbox", 220, 0, agent="sdlc",
                      prompt="{{requirement}}", output_variable="report"),
                _node("review", "human_approval", "Approve the change", 440, 0,
                      title="Approve the implemented change", details="{{report}}", risk="external_write"),
                _node("notify_done", "notification", "Notify: approved", 660, -80,
                      message="The change was approved.", severity="info"),
                _node("notify_rejected", "notification", "Notify: rejected", 660, 80,
                      message="The change was rejected.", severity="warning"),
                _node("end", "end", "Done", 880, 0),
            ],
            "edges": [
                _edge("start", "implement"), _edge("implement", "review"),
                _edge("review", "notify_done", "approved"), _edge("review", "notify_rejected", "rejected"),
                _edge("notify_done", "end"), _edge("notify_rejected", "end"),
            ],
        },
    },
    "document_approval": {
        "name": "Enterprise document approval",
        "description": "Summarize a document with policy context, check it, and route it for approval.",
        "graph": {
            "inputs": [{"name": "document_text"}],
            "outputs": [{"name": "summary"}],
            "nodes": [
                _node("start", "start", "Document submitted", 0, 0),
                _node("policy", "rag", "Find applicable policies", 200, 0,
                      question="Which policies apply to: {{document_text}}", mode="extractive",
                      output_variable="policy"),
                _node("summarize", "llm", "Summarize", 400, 0,
                      prompt="Summarize for an approver:\n{{document_text}}\nPolicies:\n{{policy.answer}}",
                      output_variable="summary"),
                _node("approve", "human_approval", "Approve the document", 600, 0,
                      title="Approve the document", details="{{summary}}", risk="internal_write"),
                _node("approved", "end", "Approved", 800, -80),
                _node("rejected", "end", "Rejected", 800, 80),
            ],
            "edges": [
                _edge("start", "policy"), _edge("policy", "summarize"), _edge("summarize", "approve"),
                _edge("approve", "approved", "approved"), _edge("approve", "rejected", "rejected"),
            ],
        },
    },
    "support_escalation": {
        "name": "Customer support escalation",
        "description": "Classify a ticket; urgent ones go to a human, others get a drafted answer.",
        "graph": {
            "inputs": [{"name": "ticket"}, {"name": "priority"}],
            "outputs": [{"name": "reply"}],
            "nodes": [
                _node("start", "start", "Ticket received", 0, 0),
                _node("route", "switch", "Priority", 200, 0,
                      cases=[{"id": "urgent", "expression": "priority == 'urgent'"},
                             {"id": "normal", "expression": "priority in ['normal', 'low']"}],
                      default_case="normal"),
                _node("escalate", "human_approval", "Escalate to the duty manager", 400, -80,
                      title="Urgent ticket", details="{{ticket}}", risk="internal_write"),
                _node("draft", "llm", "Draft a reply", 400, 80,
                      prompt="Draft a polite reply to:\n{{ticket}}", output_variable="reply"),
                _node("notify", "notification", "Notify the team", 600, -80,
                      message="Urgent ticket escalated.", severity="critical"),
                _node("end", "end", "Done", 800, 0),
            ],
            "edges": [
                _edge("start", "route"), _edge("route", "escalate", "case", "urgent"),
                _edge("route", "draft", "case", "normal"),
                _edge("escalate", "notify", "approved"), _edge("escalate", "end", "rejected"),
                _edge("notify", "end"), _edge("draft", "end"),
            ],
        },
    },
    "security_incident_review": {
        "name": "Security incident review",
        "description": "Investigate in parallel (runbook and code impact), then a reviewer decides on remediation.",
        "graph": {
            "inputs": [{"name": "incident"}, {"name": "repository_id"}],
            "outputs": [{"name": "assessment"}],
            "nodes": [
                _node("start", "start", "Incident reported", 0, 0),
                _node("fork", "parallel", "Investigate", 180, 0),
                _node("runbook", "rag", "Runbook steps", 360, -90,
                      question="Incident response steps for: {{incident}}", mode="extractive",
                      output_variable="runbook"),
                _node("scan", "sandbox_execution", "Security scan", 360, 90, repository="{{repository_id}}",
                      command="security_scan", output_variable="scan"),
                _node("join", "join", "Findings ready", 540, 0),
                _node("assess", "llm", "Assess", 720, 0,
                      prompt="Assess the incident:\n{{incident}}\nRunbook:\n{{runbook.answer}}\nScan:\n{{scan}}",
                      output_variable="assessment"),
                _node("decide", "human_approval", "Approve remediation", 900, 0,
                      title="Approve the remediation plan", details="{{assessment}}", risk="privileged"),
                _node("closed", "end", "Closed", 1080, -80),
                _node("reopened", "end", "Needs more work", 1080, 80),
                _node("failure", "error_handler", "Record assessment failure", 720, 160, action="record"),
            ],
            "edges": [
                _edge("start", "fork"), _edge("fork", "runbook"), _edge("fork", "scan"),
                _edge("runbook", "join"), _edge("scan", "join"), _edge("join", "assess"),
                _edge("assess", "decide"), _edge("decide", "closed", "approved"),
                _edge("decide", "reopened", "rejected"), _edge("assess", "failure", "error"),
                _edge("failure", "reopened"),
            ],
        },
    },
    "banking_api_change_request": {
        "name": "Banking API change request",
        "description": "Check a limit change against policy, wait for the cooling-off period, then apply it "
        "through an approved tool call.",
        "graph": {
            "inputs": [{"name": "account"}, {"name": "new_limit"}],
            "outputs": [{"name": "result"}],
            "nodes": [
                _node("start", "start", "Change requested", 0, 0),
                _node("check", "condition", "Within the cap?", 200, 0, expression="new_limit <= 25000"),
                _node("approve", "human_approval", "Risk approval", 400, -80,
                      title="Approve the daily limit change", details="Account {{account}}: {{new_limit}}",
                      risk="external_write"),
                _node("cooling", "delay", "Cooling-off period", 600, -80, duration="PT1M"),
                _node("apply", "mcp_tool", "Apply the change", 800, -80, server="desk", tool="create_ticket",
                      arguments={"title": "Daily limit change for {{account}}", "body": "{{new_limit}}"},
                      output_variable="result"),
                _node("done", "end", "Applied", 1000, -80),
                _node("refused", "end", "Refused", 600, 80),
            ],
            "edges": [
                _edge("start", "check"), _edge("check", "approve", "true"), _edge("check", "refused", "false"),
                _edge("approve", "cooling", "approved"), _edge("approve", "refused", "rejected"),
                _edge("cooling", "apply"), _edge("apply", "done"),
            ],
        },
    },
}  # fmt: skip
