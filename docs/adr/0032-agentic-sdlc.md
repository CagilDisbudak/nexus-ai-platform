# ADR-0032: Agentic SDLC workflow

- Status: Accepted
- Date: 2026-12-06

## Context

DEMO-001 asks for a software change that goes from requirement to pull request: retrieve policies, analyze the
code, plan, implement in a sandbox, test, scan, review, document, show the diff, request approval, optionally open a
pull request, and report cost, latency, tool calls, and audit records (SDLC-001 to SDLC-005). No push or pull request
may happen without approval, and retries must never create a second pull request.

## Decision

**Orchestration in the agent engine.** The workflow is an execution tree (ADR-0023). It is led by the `sdlc` agent,
whose sub-agents are Code Intelligence, Architect, Developer, QA, Security, Reviewer, and Documentation. The set is
installed with `POST /api/v1/agents/defaults?set=sdlc`. The lead's instructions list the twelve stages in order:

1. requirement analysis
2. repository inspection
3. policy retrieval
4. architecture planning
5. implementation approval
6. code generation
7. test execution
8. security scanning
9. code review
10. documentation
11. final approval
12. pull request and report

Each specialist gets only the tools its role needs. For example, Security can scan and read but not write, and
Reviewer can read the diff and run tests.

**Context.** An execution carries `context.repository_id` (a knowledge engine repository). It is checked at
submission and inherited by every sub-agent.

**Tools.** Code and sandbox tools call the knowledge engine (ADR-0031) and the sandbox runner (ADR-0030) with the
execution's delegation token. Their permissions are `repository:read` and `sandbox:execute`, re-checked on every
call.

| Kind | Tools |
|---|---|
| Code tools | `repo_summary`, `repo_tree`, `read_file`, `search_code`, `code_impact` |
| Sandbox tools | `sandbox_read_file`, `sandbox_write_file`, `sandbox_apply_patch`, `sandbox_run_tests`, `sandbox_security_scan`, `sandbox_diff`, `sandbox_commit` |

The first sandbox tool of a tree creates the sandbox. The runner makes creation idempotent per root execution, so
every agent of the tree works on the same isolated copy.

**Two human approvals, both in the approval center (ADR-0028):**

- **Plan.** `request_approval` (stage `plan`) creates a request whose action is
  `{server: "nexusai", tool: "sdlc.plan", arguments: {summary, details, execution_id}}`. The execution waits without
  a worker and continues after the decision. Rejections and change requests return to the lead with the approver's
  comment.
- **Change.** The pull request tool's arguments contain the exact patch. The approval therefore binds the code that
  will be submitted, and it is single-use. Without a pull request tool, the lead asks for a `change` approval with
  the diff.

**Pull request target.**

- The demo code host on `mcp-demo-server` provides `create_pull_request` as an external write, plus
  `list_pull_requests` and `get_pull_request`. It stores pull requests and allows one per branch, so a repeated
  request returns the existing one.
- When the tool is enabled in the hub, installing the SDLC set gives it to the lead.
- GitHub's remote MCP server can be registered instead. It is optional and not verified against a live account.

**Exactly one pull request.** Three mechanisms protect against duplicates:

1. The tool call is keyed by its invocation, so a completed call is replayed after a crash instead of being
   repeated.
2. The approval is consumed once.
3. The demo host is idempotent per branch.

The engine test kills the worker right after the pull request is created and then resumes: one pull request.

**Report.** `GET /api/v1/agents/executions/{id}/report` is computed from records, never written by a model:

- duration, model calls, tokens, and cost;
- every agent of the tree;
- tool calls by tool and outcome;
- approvals;
- the latest test and scan results, and the diff statistics;
- pull requests and artifacts;
- the audit actions this service recorded for the tree.

The lead's own Markdown report is saved as an artifact.

## Alternatives

- **A fixed pipeline instead of an agent-led tree:** more predictable, but it cannot adapt, for example to failing
  tests or a rejected plan. The stage list in the lead's instructions, plus approvals enforced outside the model,
  keeps adaptation without giving up control.
- **Pushing branches from the sandbox:** the sandbox has no network by design. Pull requests leave only through an
  approved MCP call.
- **One sandbox per agent:** isolates agents from each other, but Developer, QA, and Documentation must see each
  other's changes.

## Consequences

- The demonstration runs without external accounts: knowledge engine, sandbox runner, demo code host, and a local
  model.
- The model can skip or reorder stages. Approvals, permissions, and sandbox isolation do not depend on the model
  following its instructions.

## Trade-offs

- Specialists run inline in the lead's worker (ADR-0023), so a long SDLC run occupies one worker slot.
- Instructions are tuned for capable models. Small local models may need more iterations or may stop early. The
  report shows exactly what happened.

## Current implementation status

Implemented in Phase 6:

- Agent engine: `nexus_agents/code_tools.py`, `defaults.py` (SDLC set), `api/executions.py` (context and report),
  and migration 0003.
- Demo server: pull request tools in `nexus_mcp_demo`.

`test_sdlc.py` covers:

- the full flow, with both approvals and a worker crash right after the pull request;
- a rejected change that opens no pull request;
- repository checks.
