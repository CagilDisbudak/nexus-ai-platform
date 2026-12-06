# ADR-0026: MCP integration hub

- Status: Accepted
- Date: 2026-12-06

## Context

Agents need external tools: issue trackers, repositories, internal APIs (MCP-001 to MCP-008). The Model Context
Protocol (MCP) standardizes how tools are discovered and called. The risks of connecting a multi-tenant
platform to arbitrary tool servers are:

- **Command execution:** stdio servers are local commands.
- **SSRF:** HTTP servers are arbitrary URLs.
- **Leaked credentials.**
- **Cross-tenant data mixing.**
- **Untrusted text reaching the model:** tool descriptions and outputs can carry instructions.
- **Rug pulls:** a server that changes a tool after it was reviewed.

## Decision

**Service and data.** A dedicated FastAPI service, `mcp-hub` (`nexus_hub`), owns `nexus_integrations`:

- MCP servers, scoped to a workspace;
- encrypted credentials;
- discovered tools with their policy;
- invocation records;
- an audit outbox.

It is the only component that talks to MCP servers, and therefore the policy enforcement point for every tool
call. The hub never decides who a caller is: it forwards the caller's credential to the control plane, like
every other service (ADR-0014). That credential can be a person's token, an API key, or an agent's delegation
token (ADR-0022).

**SDK and transports.** The hub uses the official MCP Python SDK (`mcp` 2.3) as a client, over Streamable HTTP
and stdio. A new connection is opened per operation. Discovery covers tools, plus the number of resources and
prompts. Health is checked with `tools/list`, because `ping` was removed in protocol 2026-07-28.

**HTTP servers.**

- The URL is checked against the gateway's SSRF rules at registration and before every connection:
  link-local, metadata, unspecified, multicast, and reserved addresses are refused; loopback only when
  `NEXUS_HUB_ALLOW_LOOPBACK` is set (never in production); private networks are configurable.
- The SDK does not follow redirects to another origin.
- A credential is an HTTP header (default `Authorization`) encrypted with AES-256-GCM, bound to the server ID.
  It is write-only: responses show only that one exists and its last four characters.
- The hub sends `X-NexusAI-Workspace-Id`, so multi-tenant servers can partition their data.

**stdio servers.** Tenants never supply commands. An operator lists the allowed commands in
`NEXUS_HUB_STDIO_SERVERS`, and a workspace can only pick one by key. The SDK starts the process with a minimal
inherited environment (no hub secrets), plus `NEXUS_MCP_DEMO_PARTITION` for the workspace.

**Discovery and review.**

- New tools are stored **disabled**, with a suggested risk category (ADR-0027).
- An administrator with `integration:manage` reviews a tool before enabling it: confirms its category, sets its
  approval policy, and can set output and time limits.
- A fingerprint of the description, input schema, and annotations is stored. If a later discovery reports a
  different fingerprint, the tool is disabled and marked `changed` until it is reviewed again.
- Tools the server no longer offers are marked `missing` and disabled.

**Calls.** `POST /api/v1/integrations/tools/invoke`:

1. Resolves `<server key>/<tool name>` in the caller's workspace.
2. Requires the tool to be enabled and reviewed.
3. Checks the category's permission and validates the arguments against the tool's JSON Schema (Draft
   2020-12).
4. Applies the approval policy (ADR-0028).
5. Calls the tool under a deadline (tool or server timeout, at most 120 s).
6. Truncates text output to the tool's limit (16 KiB by default) and drops structured output that is too large.
7. Records the invocation with its action hash, approval, acting service, and outcome. Outputs are never stored.

**Untrusted text.** Descriptions and outputs are stored and returned as data. Text from a server can never
enable a tool, change a category, or cause a call. The agent engine marks MCP descriptions as untrusted when it
offers them to a model, and wraps outputs as data.

**Demonstration server.** `mcp-demo-server` (`nexus_mcp_demo`) is a credential-free service desk with:

- tools in every category except privileged;
- a resource and a prompt;
- SQLite state partitioned by workspace.

It is served over Streamable HTTP in Compose (with DNS-rebinding protection) and available over stdio
through the operator allowlist.

**GitHub and other integrations.** Any remote MCP server that speaks Streamable HTTP can be registered with a
credential header, for example GitHub's remote MCP server with a personal access token. These integrations
are optional and are not verified against live accounts.

## Alternatives

- **Calling MCP servers directly from the agent engine:** spreads credentials and policy across workers, and
  leaves direct human tool use (and later the workflow engine) without a single enforcement point.
- **Tenant-supplied stdio commands:** arbitrary command execution on the hub host.
- **Persistent pooled connections:** lower latency, but sessions would have to be scoped per tenant and
  credential, and recovered after restarts. A connection per call is simpler and adequate for agent pacing.
- **Trusting MCP annotations for policy:** they are hints from the server, so a hostile server could declare a
  destructive tool read-only.

## Consequences

- Every MCP call, whether from a person, an API key, or an agent, goes through the same checks and audit trail.
- Adding a server is safe by default: nothing runs until a person reviews each tool.
- Each call opens a connection: tens of milliseconds over HTTP, and a process start over stdio.

## Trade-offs

- **SSRF:** DNS rebinding between the check and the SDK's own connection remains possible, as in the gateway.
- **Code:** the SSRF guard is a copy of the gateway's module (to be shared in `nexus_service`, Phase 11).
- **Outputs:** structured outputs larger than the limit are dropped rather than truncated, which keeps them
  valid JSON.

## Current implementation status

Implemented in Phase 5: `services/mcp-hub` and `services/mcp-demo-server`. Tests cover:

- registration and discovery;
- review and rug-pull handling;
- SSRF, credentials, and the stdio allowlist;
- the policy-enforcing call path with approvals, output limits, and timeouts;
- health checks and tenant isolation;
- real stdio and Streamable HTTP transports.
