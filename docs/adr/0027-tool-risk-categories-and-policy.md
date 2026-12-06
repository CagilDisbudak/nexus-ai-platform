# ADR-0027: Tool risk categories and the policy check

- Status: Accepted
- Date: 2026-12-06

## Context

MCP-006 requires risk categories (read-only, internal write, external write, privileged, destructive) and a
policy check on every invocation, with explicit approval for sensitive and external state changes. APR-003
lists actions that always need approval: external repository changes, pull request and external issue creation,
privileged Kubernetes actions, and sensitive data access. MCP servers describe their own tools, which makes those
descriptions untrusted.

## Decision

**Categories.** Every tool has one of five categories: `read_only`, `internal_write`, `external_write`,
`privileged`, or `destructive`.

**Suggestion, not trust.** When a tool is discovered, the hub suggests a category from its MCP annotations,
conservatively. The first matching rule applies:

1. `destructiveHint` → destructive.
2. `openWorldHint` → external write.
3. `readOnlyHint` → read-only.
4. Otherwise → internal write.

The tool stays disabled until an administrator confirms or changes the category and enables it.

**Permissions.**

| Category | Permission required |
|---|---|
| Read-only | `tool:execute_read` |
| Every other category | `tool:execute_write` |

The permission is checked for the actual caller. For an agent, that is its delegation, which is the requester's
current permissions narrowed to the agent's scopes.

**Approval.**

| Category | Approval |
|---|---|
| External write, privileged, destructive | Always required |
| Internal write | Required when the tool's policy says so (`approval_required`) |
| Read-only | Never required |

The approval binds the exact call (ADR-0028).

**Other checks, in this order:**

1. The tool exists in the caller's workspace and is enabled and reviewed.
2. The caller holds the category's permission.
3. The arguments are valid against the tool's input schema.
4. The approval is checked.
5. The call runs under a deadline, with an output limit.

Refusals are recorded and audited (`tool.denied`). Successful and failed calls are audited (`tool.invoked`,
`tool.failed`), as are approval requests (`tool.approval_requested`).

**Agents.**

- An agent version lists its MCP tools by qualified name. The list is checked against the hub's catalog when
  the version is created.
- At run time, only tools that are still enabled are offered.
- A delegation for an agent with MCP tools carries `integration:read`, `tool:execute_read`, and
  `tool:execute_write`, each still intersected with the requester's permissions. The hub's per-category check
  remains authoritative.

## Alternatives

- **Per-tool permission codes:** finer grained, but the catalog would grow with every server. Categories plus
  per-tool enablement give administrators the same control with a stable permission catalog.
- **Approval for every write:** safe, but noisy. Internal writes are configurable instead.
- **Allowing policies to depend on argument values (for example cost thresholds):** planned. Cost thresholds
  belong to the workflow engine and budgets (Phase 8), and the action hash already binds the values.

## Consequences

- A hostile description or annotation cannot make a tool callable, lower its category, or skip an approval.
- Administrators review each tool once, and again only when the server changes it.

## Trade-offs

- **`privileged`** exists for administrators to assign (for example Kubernetes or IAM actions); no annotation
  suggests it.
- **Internal writes:** whether they need approval is decided per tool, not per workspace.

## Current implementation status

Implemented in Phase 5: `nexus_hub/policy.py`, `services.py`, `api/routes.py`, and in the agent engine
`tool_catalog.py` (`McpToolSpec`) and `tools.py` (`_call_mcp`). Tests cover every category, permission
refusals, schema validation, the internal-write policy, and hostile descriptions and outputs.
