import type { ServiceAccountRoleAssignment } from "@/lib/api/service-accounts";
import type { Permission, Role } from "@/lib/api/types";

/**
 * The permissions a service account holds for an API key: organization-wide roles apply everywhere,
 * workspace roles only to keys restricted to that workspace (and only their workspace permissions).
 * Mirrors `service_account_permissions` in the control plane, which remains authoritative.
 */
export function accountPermissions(
  assignments: ServiceAccountRoleAssignment[],
  roles: Role[],
  catalog: Permission[],
  workspaceId: string | null,
): Set<string> {
  const workspaceLevel = new Set(
    catalog.filter((permission) => permission.scope_level === "workspace").map((p) => p.code),
  );
  const held = new Set<string>();
  for (const assignment of assignments) {
    const role = roles.find((item) => item.key === assignment.role);
    if (!role) continue;
    if (assignment.workspace === null) {
      for (const code of role.permissions) held.add(code);
    } else if (workspaceId !== null && assignment.workspace.id === workspaceId) {
      for (const code of role.permissions) if (workspaceLevel.has(code)) held.add(code);
    }
  }
  return held;
}

/** Scopes a key may get: grantable, valid for the restriction, and held by the account and by you. */
export function grantableScopes(
  catalog: Permission[],
  account: ReadonlySet<string>,
  creator: ReadonlySet<string>,
  workspaceRestricted: boolean,
): Permission[] {
  return catalog.filter(
    (permission) =>
      permission.grantable_to_api_keys &&
      permission.scope_level !== "platform" &&
      (!workspaceRestricted || permission.scope_level === "workspace") &&
      account.has(permission.code) &&
      creator.has(permission.code),
  );
}
