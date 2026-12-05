/** Helpers for permission-aware UI. The backend remains the enforcement point. */

export type PermissionSource = { my_permissions: string[] } | null | undefined;

export function can(source: PermissionSource, permission: string): boolean {
  return Boolean(source?.my_permissions.includes(permission));
}

export const CLASSIFICATION_LABELS = {
  public: "Public",
  internal: "Internal",
  confidential: "Confidential",
  restricted: "Restricted",
} as const;
