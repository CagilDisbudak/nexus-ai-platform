export interface GrantDraft {
  key: number;
  role: string;
  /** "organization" or a workspace id. */
  scope: string;
}

export const ORGANIZATION_SCOPE = "organization";

export function validateGrants(grants: GrantDraft[]): string | null {
  if (grants.length === 0) return "Assign at least one role.";
  if (grants.some((grant) => !grant.role)) return "Select a role for every row.";
  const unique = new Set(grants.map((grant) => `${grant.role}@${grant.scope}`));
  if (unique.size !== grants.length)
    return "Each role and scope combination can only be assigned once.";
  return null;
}

export function toGrantPayload(grant: GrantDraft): { role: string; workspace_id: string | null } {
  return {
    role: grant.role,
    workspace_id: grant.scope === ORGANIZATION_SCOPE ? null : grant.scope,
  };
}
