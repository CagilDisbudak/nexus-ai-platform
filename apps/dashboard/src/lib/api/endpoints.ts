import { apiRequest } from "@/lib/api/client";
import type {
  APIKey,
  APIKeyCreated,
  AuditEvent,
  CursorPage,
  DataClassification,
  Member,
  Organization,
  OrganizationDetail,
  Paginated,
  Permission,
  Role,
  RoleAssignment,
  Session,
  SystemHealth,
  TokenResponse,
  User,
  Workspace,
  WorkspaceDetail,
} from "@/lib/api/types";

const v1 = "/api/v1";

export interface RoleGrantInput {
  role: string;
  workspace_id?: string | null;
}

export interface AuditFilters {
  action?: string;
  outcome?: string;
  limit?: number;
}

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  // --- Authentication -------------------------------------------------------------------------
  /** `invitation_token` joins the inviting organization (required when registration is invite-only). */
  register: (body: {
    email: string;
    password: string;
    display_name: string;
    invitation_token?: string;
  }) => apiRequest<TokenResponse>(`${v1}/auth/register`, { method: "POST", body, auth: false }),
  login: (body: { email: string; password: string }) =>
    apiRequest<TokenResponse>(`${v1}/auth/login`, { method: "POST", body, auth: false }),
  logout: () => apiRequest<void>(`${v1}/auth/logout`, { method: "POST", body: {} }),

  // --- Current user ---------------------------------------------------------------------------
  me: () => apiRequest<User>(`${v1}/users/me`),
  updateMe: (body: { display_name: string }) =>
    apiRequest<User>(`${v1}/users/me`, { method: "PATCH", body }),
  changePassword: (body: { current_password: string; new_password: string }) =>
    apiRequest<{ revoked_sessions: number }>(`${v1}/users/me/password`, { method: "POST", body }),
  sessions: () => apiRequest<Session[]>(`${v1}/users/me/sessions`),
  revokeSession: (sessionId: string) =>
    apiRequest<void>(`${v1}/users/me/sessions/${sessionId}`, { method: "DELETE" }),

  // --- Organizations --------------------------------------------------------------------------
  organizations: () => apiRequest<Organization[]>(`${v1}/organizations`),
  organization: (organizationId: string) =>
    apiRequest<OrganizationDetail>(`${v1}/organizations/${organizationId}`),
  createOrganization: (body: { name: string; slug?: string }) =>
    apiRequest<OrganizationDetail>(`${v1}/organizations`, { method: "POST", body }),
  updateOrganization: (organizationId: string, body: { name: string }) =>
    apiRequest<OrganizationDetail>(`${v1}/organizations/${organizationId}`, {
      method: "PATCH",
      body,
    }),

  // --- Workspaces -----------------------------------------------------------------------------
  workspaces: (organizationId: string) =>
    apiRequest<Workspace[]>(`${v1}/organizations/${organizationId}/workspaces`),
  workspace: (workspaceId: string) =>
    apiRequest<WorkspaceDetail>(`${v1}/workspaces/${workspaceId}`),
  createWorkspace: (
    organizationId: string,
    body: {
      name: string;
      slug?: string;
      description?: string;
      data_classification: DataClassification;
    },
  ) =>
    apiRequest<Workspace>(`${v1}/organizations/${organizationId}/workspaces`, {
      method: "POST",
      body,
    }),
  updateWorkspace: (
    workspaceId: string,
    body: Partial<{
      name: string;
      slug: string;
      description: string;
      data_classification: DataClassification;
    }>,
  ) => apiRequest<WorkspaceDetail>(`${v1}/workspaces/${workspaceId}`, { method: "PATCH", body }),

  // --- Members and role assignments -------------------------------------------------------------
  members: (organizationId: string, params: { search?: string; limit?: number; offset?: number }) =>
    apiRequest<Paginated<Member>>(`${v1}/organizations/${organizationId}/members${query(params)}`),
  addMember: (
    organizationId: string,
    body: { email: string; role_assignments: RoleGrantInput[] },
  ) =>
    apiRequest<Member>(`${v1}/organizations/${organizationId}/members`, { method: "POST", body }),
  removeMember: (organizationId: string, membershipId: string) =>
    apiRequest<void>(`${v1}/organizations/${organizationId}/members/${membershipId}`, {
      method: "DELETE",
    }),
  createRoleAssignment: (
    organizationId: string,
    body: { user_id: string; role: string; workspace_id?: string | null },
  ) =>
    apiRequest<RoleAssignment>(`${v1}/organizations/${organizationId}/role-assignments`, {
      method: "POST",
      body,
    }),
  deleteRoleAssignment: (organizationId: string, assignmentId: string) =>
    apiRequest<void>(`${v1}/organizations/${organizationId}/role-assignments/${assignmentId}`, {
      method: "DELETE",
    }),

  // --- Roles and permissions --------------------------------------------------------------------
  roles: () => apiRequest<Role[]>(`${v1}/roles`),
  permissions: () => apiRequest<Permission[]>(`${v1}/permissions`),

  // --- API keys ---------------------------------------------------------------------------------
  apiKeys: (organizationId: string, params: { owner?: "me" | "all"; limit?: number } = {}) =>
    apiRequest<Paginated<APIKey>>(`${v1}/organizations/${organizationId}/api-keys${query(params)}`),
  createApiKey: (
    organizationId: string,
    body: {
      name: string;
      scopes: string[];
      workspace_id?: string | null;
      expires_in_days?: number;
    },
  ) =>
    apiRequest<APIKeyCreated>(`${v1}/organizations/${organizationId}/api-keys`, {
      method: "POST",
      body,
    }),
  revokeApiKey: (organizationId: string, keyId: string) =>
    apiRequest<void>(`${v1}/organizations/${organizationId}/api-keys/${keyId}`, {
      method: "DELETE",
    }),

  // --- Audit and system -------------------------------------------------------------------------
  auditEvents: (organizationId: string, filters: AuditFilters) =>
    apiRequest<CursorPage<AuditEvent>>(
      `${v1}/organizations/${organizationId}/audit-events${query({ ...filters })}`,
    ),
  auditPage: (url: string) => apiRequest<CursorPage<AuditEvent>>(url),
  systemHealth: () => apiRequest<SystemHealth>(`${v1}/system/health`),
};

export const queryKeys = {
  organizations: ["organizations"] as const,
  organization: (organizationId: string) => ["organizations", organizationId] as const,
  workspaces: (organizationId: string) => ["organizations", organizationId, "workspaces"] as const,
  workspace: (workspaceId: string) => ["workspaces", workspaceId] as const,
  members: (organizationId: string, search: string, offset: number) =>
    ["organizations", organizationId, "members", { search, offset }] as const,
  membersRoot: (organizationId: string) => ["organizations", organizationId, "members"] as const,
  apiKeys: (organizationId: string) => ["organizations", organizationId, "api-keys"] as const,
  audit: (organizationId: string, filters: AuditFilters) =>
    ["organizations", organizationId, "audit", filters] as const,
  auditRoot: (organizationId: string) => ["organizations", organizationId, "audit"] as const,
  roles: ["roles"] as const,
  permissions: ["permissions"] as const,
  sessions: ["sessions"] as const,
  systemHealth: ["system-health"] as const,
};
