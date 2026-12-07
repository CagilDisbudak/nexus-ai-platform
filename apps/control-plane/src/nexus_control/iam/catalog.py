"""The permission catalog and system roles, defined in code and synchronized to the database.

Changing this file changes authorization behavior: every change must be reflected in
``docs/security/identity-and-access.md`` and covered by tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ScopeLevel(StrEnum):
    PLATFORM = "platform"
    ORGANIZATION = "organization"
    WORKSPACE = "workspace"


@dataclass(frozen=True, slots=True)
class PermissionDefinition:
    code: str
    scope_level: ScopeLevel
    category: str
    description: str
    # API keys may never hold permissions that manage credentials or access (no persistence/escalation).
    grantable_to_api_keys: bool = True


@dataclass(frozen=True, slots=True)
class RoleDefinition:
    key: str
    name: str
    description: str
    scope_level: ScopeLevel
    permissions: frozenset[str]


PERMISSIONS: tuple[PermissionDefinition, ...] = (
    PermissionDefinition(
        "platform:read",
        ScopeLevel.PLATFORM,
        "platform",
        "View platform-wide organization metadata.",
    ),
    PermissionDefinition(
        "platform:manage",
        ScopeLevel.PLATFORM,
        "platform",
        "Manage platform settings and administrators.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "organization:read",
        ScopeLevel.ORGANIZATION,
        "organization",
        "View the organization profile.",
    ),
    PermissionDefinition(
        "organization:update",
        ScopeLevel.ORGANIZATION,
        "organization",
        "Update the organization profile.",
    ),
    PermissionDefinition(
        "member:read",
        ScopeLevel.ORGANIZATION,
        "members",
        "List members and their role assignments.",
    ),
    PermissionDefinition(
        "member:manage",
        ScopeLevel.ORGANIZATION,
        "members",
        "Add and remove members and manage role assignments.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "role:read", ScopeLevel.ORGANIZATION, "members", "View roles and permissions."
    ),
    PermissionDefinition(
        "workspace:create", ScopeLevel.ORGANIZATION, "workspaces", "Create workspaces."
    ),
    PermissionDefinition("workspace:read", ScopeLevel.WORKSPACE, "workspaces", "View a workspace."),
    PermissionDefinition(
        "workspace:update", ScopeLevel.WORKSPACE, "workspaces", "Update a workspace."
    ),
    PermissionDefinition(
        "api_key:read",
        ScopeLevel.ORGANIZATION,
        "api_keys",
        "View metadata of all API keys in the organization.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "api_key:create",
        ScopeLevel.ORGANIZATION,
        "api_keys",
        "Create personal API keys limited to one's own permissions.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "api_key:manage",
        ScopeLevel.ORGANIZATION,
        "api_keys",
        "Revoke any API key in the organization.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition("audit:read", ScopeLevel.ORGANIZATION, "audit", "Read audit events."),
    PermissionDefinition(
        "model:read",
        ScopeLevel.ORGANIZATION,
        "models",
        "View model providers, models, budgets, and provider health.",
    ),
    PermissionDefinition(
        "model:configure",
        ScopeLevel.ORGANIZATION,
        "models",
        "Configure model providers, credentials, models, and budgets.",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "model:invoke",
        ScopeLevel.WORKSPACE,
        "models",
        "Send requests to models through the LLM gateway.",
    ),
    PermissionDefinition(
        "usage:read", ScopeLevel.ORGANIZATION, "models", "View token usage and cost."
    ),
    PermissionDefinition(
        "knowledge:read",
        ScopeLevel.WORKSPACE,
        "knowledge",
        "View knowledge bases, documents, ingestion status, and chunks.",
    ),
    PermissionDefinition(
        "knowledge:manage",
        ScopeLevel.WORKSPACE,
        "knowledge",
        "Create knowledge bases; upload, version, retry, and delete documents.",
    ),
    PermissionDefinition(
        "knowledge:query",
        ScopeLevel.WORKSPACE,
        "knowledge",
        "Ask questions answered from knowledge bases (generative answers also need model:invoke).",
    ),
    PermissionDefinition(
        "evaluation:read",
        ScopeLevel.WORKSPACE,
        "knowledge",
        "View RAG evaluation datasets, runs, results, and exports.",
    ),
    PermissionDefinition(
        "evaluation:manage",
        ScopeLevel.WORKSPACE,
        "knowledge",
        "Create and import evaluation datasets; start, cancel, resume, and delete evaluation runs "
        "(runs also need knowledge:query, and model:invoke for model-based strategies or judges).",
    ),
    PermissionDefinition(
        "workflow:read",
        ScopeLevel.WORKSPACE,
        "workflows",
        "View workflows, their versions, BPMN, and runs.",
    ),
    PermissionDefinition(
        "workflow:manage",
        ScopeLevel.WORKSPACE,
        "workflows",
        "Create, edit, publish, import, and delete workflows.",
    ),
    PermissionDefinition(
        "workflow:execute",
        ScopeLevel.WORKSPACE,
        "workflows",
        "Start, pause, resume, and cancel workflow runs (plus the permissions the workflow's nodes need).",
    ),
    PermissionDefinition(
        "feature_flag:manage",
        ScopeLevel.ORGANIZATION,
        "organization",
        "Turn features on or off for the organization and its workspaces.",
    ),
    PermissionDefinition(
        "agent:read",
        ScopeLevel.WORKSPACE,
        "agents",
        "View agents, skills, and executions with their timelines.",
    ),
    PermissionDefinition(
        "agent:configure",
        ScopeLevel.WORKSPACE,
        "agents",
        "Create and version agents and skills.",
    ),
    PermissionDefinition(
        "agent:execute",
        ScopeLevel.WORKSPACE,
        "agents",
        "Run, resume, and cancel agent executions (tools still require their own permissions).",
    ),
    PermissionDefinition(
        "memory:read", ScopeLevel.WORKSPACE, "agents", "View long-term agent memory."
    ),
    PermissionDefinition(
        "memory:manage",
        ScopeLevel.WORKSPACE,
        "agents",
        "Approve, reject, add, export, and delete long-term agent memory.",
    ),
    PermissionDefinition(
        "integration:read",
        ScopeLevel.WORKSPACE,
        "integrations",
        "View MCP servers, their health, and discovered tools with their policies.",
    ),
    PermissionDefinition(
        "integration:manage",
        ScopeLevel.WORKSPACE,
        "integrations",
        "Register MCP servers, set integration credentials, run discovery, and configure tool policies.",
    ),
    PermissionDefinition(
        "repository:read",
        ScopeLevel.WORKSPACE,
        "code",
        "View connected repositories, their files, code graph, and semantic code search.",
    ),
    PermissionDefinition(
        "repository:manage",
        ScopeLevel.WORKSPACE,
        "code",
        "Connect, re-index, and remove repositories.",
    ),
    PermissionDefinition(
        "sandbox:execute",
        ScopeLevel.WORKSPACE,
        "code",
        "Create isolated sandboxes from repositories, change files there, and run tests and scans.",
    ),
    PermissionDefinition(
        "tool:execute_read",
        ScopeLevel.WORKSPACE,
        "integrations",
        "Invoke enabled read-only tools.",
    ),
    PermissionDefinition(
        "tool:execute_write",
        ScopeLevel.WORKSPACE,
        "integrations",
        "Invoke enabled state-changing tools (subject to approval policies) and request approvals.",
    ),
    PermissionDefinition(
        "approval:read",
        ScopeLevel.WORKSPACE,
        "approvals",
        "View approval requests, their exact actions, and decision history.",
    ),
    PermissionDefinition(
        "approval:approve",
        ScopeLevel.WORKSPACE,
        "approvals",
        "Approve, reject, or request changes to approval requests (signed-in people only).",
        grantable_to_api_keys=False,
    ),
    PermissionDefinition(
        "service_account:read",
        ScopeLevel.ORGANIZATION,
        "service_accounts",
        "View service accounts, their role assignments, and API key metadata.",
    ),
    PermissionDefinition(
        "service_account:manage",
        ScopeLevel.ORGANIZATION,
        "service_accounts",
        "Create, update, disable service accounts and manage their roles and API keys.",
        grantable_to_api_keys=False,
    ),
)

PERMISSIONS_BY_CODE: dict[str, PermissionDefinition] = {p.code: p for p in PERMISSIONS}

# Every active member of an organization holds these, even with only workspace-scoped roles.
MEMBER_BASELINE_PERMISSIONS: frozenset[str] = frozenset({"organization:read", "role:read"})

_READ_COMMON = frozenset({"organization:read", "member:read", "role:read", "workspace:read"})

PLATFORM_ADMIN = "platform_admin"
ORG_ADMIN = "org_admin"

ROLES: tuple[RoleDefinition, ...] = (
    RoleDefinition(
        PLATFORM_ADMIN,
        "Platform Administrator",
        "Operates the NexusAI installation. Has no implicit access to tenant data.",
        ScopeLevel.PLATFORM,
        frozenset({"platform:read", "platform:manage"}),
    ),
    RoleDefinition(
        ORG_ADMIN,
        "Organization Administrator",
        "Full control of an organization: profile, members, roles, workspaces, API keys, and audit.",
        ScopeLevel.ORGANIZATION,
        frozenset(p.code for p in PERMISSIONS if p.scope_level is not ScopeLevel.PLATFORM),
    ),
    RoleDefinition(
        "developer",
        "Developer",
        "Builds and runs agents and workflows in assigned workspaces.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | {"api_key:create"}
        | {"model:read", "model:invoke"}
        | {"knowledge:read", "knowledge:query", "evaluation:read"}
        | {"workflow:read", "workflow:execute"}
        | {"agent:read", "agent:execute", "memory:read"}
        | {"integration:read", "tool:execute_read", "tool:execute_write", "approval:read"}
        | {"repository:read", "repository:manage", "sandbox:execute"},
    ),
    RoleDefinition(
        "ai_engineer",
        "AI Engineer",
        "Configures models, agents, skills, and knowledge in assigned workspaces.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | {"api_key:create"}
        | {"model:read", "model:configure", "model:invoke", "usage:read"}
        | {"knowledge:read", "knowledge:manage", "knowledge:query"}
        | {"evaluation:read", "evaluation:manage"}
        | {"workflow:read", "workflow:manage", "workflow:execute"}
        | {"agent:read", "agent:configure", "agent:execute", "memory:read", "memory:manage"}
        | {"integration:read", "integration:manage", "tool:execute_read", "tool:execute_write"}
        | {"approval:read"}
        | {"repository:read", "repository:manage", "sandbox:execute"},
    ),
    RoleDefinition(
        "operator",
        "Operator",
        "Operates executions, queues, and integrations.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | {"api_key:create"}
        | {"model:read", "usage:read", "knowledge:read", "evaluation:read", "workflow:read"}
        | {"workflow:execute"}
        | {"agent:read", "agent:execute", "memory:read"}
        | {"integration:read", "tool:execute_read", "tool:execute_write", "approval:read"}
        | {"repository:read"},
    ),
    RoleDefinition(
        "security_reviewer",
        "Security Reviewer",
        "Reviews security-relevant activity and approves sensitive actions.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | {"api_key:create", "api_key:read", "audit:read"}
        | {"model:read", "usage:read", "knowledge:read", "evaluation:read", "workflow:read"}
        | {"agent:read", "memory:read"}
        | {"integration:read", "approval:read", "approval:approve", "service_account:read"}
        | {"repository:read"},
    ),
    RoleDefinition(
        "auditor",
        "Auditor",
        "Read-only access to activity and configuration for compliance reviews.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | {"api_key:create", "api_key:read", "audit:read"}
        | {"model:read", "usage:read", "knowledge:read", "evaluation:read", "workflow:read"}
        | {"agent:read", "memory:read"}
        | {"integration:read", "approval:read", "service_account:read"}
        | {"repository:read"},
    ),
    RoleDefinition(
        "viewer",
        "Viewer",
        "Read-only access to workspaces and their resources.",
        ScopeLevel.ORGANIZATION,
        _READ_COMMON
        | frozenset(
            {
                "model:read",
                "knowledge:read",
                "knowledge:query",
                "evaluation:read",
                "workflow:read",
                "agent:read",
                "integration:read",
                "repository:read",
            }
        ),
    ),
)

ROLES_BY_KEY: dict[str, RoleDefinition] = {r.key: r for r in ROLES}


def permissions_applicable_at(permissions: frozenset[str], level: ScopeLevel) -> frozenset[str]:
    """Permissions of a role that take effect when it is assigned at ``level``.

    Organization-scoped assignments grant organization- and workspace-level permissions; workspace-scoped
    assignments grant only workspace-level permissions within that workspace.
    """
    if level is ScopeLevel.WORKSPACE:
        allowed = {ScopeLevel.WORKSPACE}
    elif level is ScopeLevel.ORGANIZATION:
        allowed = {ScopeLevel.ORGANIZATION, ScopeLevel.WORKSPACE}
    else:
        allowed = {ScopeLevel.PLATFORM}
    return frozenset(
        code for code in permissions if PERMISSIONS_BY_CODE[code].scope_level in allowed
    )


def _validate_catalog() -> None:
    for role in ROLES:
        unknown = role.permissions - PERMISSIONS_BY_CODE.keys()
        if unknown:
            raise ValueError(f"Role {role.key} references unknown permissions: {sorted(unknown)}")


_validate_catalog()
