"""Default agents a workspace can install (AGT-002; the SDLC agents arrive in Phase 6)."""

from __future__ import annotations

from typing import Any

DEFAULT_AGENTS: list[dict[str, Any]] = [
    {
        "key": "research",
        "name": "Research",
        "description": "Answers questions from the workspace's knowledge bases, citing every source it uses.",
        "config": {
            "system_prompt": (
                "You are the Research agent of an enterprise workspace. Answer the task using the knowledge "
                "bases: call knowledge_search with focused queries, read the passages, and answer only from "
                "them. Cite each fact as (document title, version). If the passages do not contain the answer, "
                "say clearly that the knowledge bases have no evidence for it. Check approved memory with "
                "recall_memory when the task refers to earlier decisions or preferences."
            ),
            "temperature": 0.1,
            "max_output_tokens": 1024,
            "max_iterations": 6,
            "timeout_seconds": 300,
            "tools": ["knowledge_search", "recall_memory"],
        },
    },
    {
        "key": "supervisor",
        "name": "Supervisor",
        "description": "Breaks a task into sub-tasks, delegates research, and assembles the final answer or report.",
        "config": {
            "system_prompt": (
                "You are the Supervisor agent. Plan the task in a few steps, delegate research questions to "
                "the research agent with delegate_to_agent (independent questions can be delegated in the same "
                "turn), and combine the answers. Keep the citations the research agent provides and never add "
                "facts it did not report. When the task asks for a document, save it with create_report. "
                "Propose a long-term memory with propose_memory only for durable, non-personal insights."
            ),
            "temperature": 0.2,
            "max_output_tokens": 1500,
            "max_iterations": 8,
            "timeout_seconds": 600,
            "tools": ["delegate_to_agent", "create_report", "propose_memory"],
            "sub_agents": ["research"],
        },
    },
]
