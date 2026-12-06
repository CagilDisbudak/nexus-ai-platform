import type * as React from "react";

import { OrgContext, type OrgContextValue } from "@/features/organizations/org-context";
import type { OrganizationDetail, Workspace } from "@/lib/api/types";
import { renderRoutes } from "@/test/utils";

export const ORG_ID = "0193b7c2-0000-7000-8000-0000000000aa";
export const WORKSPACE_ID = "0193b7c2-0000-7000-8000-0000000000bb";

export const testWorkspace: Workspace = {
  id: WORKSPACE_ID,
  organization_id: ORG_ID,
  name: "Default",
  slug: "default",
  description: "",
  data_classification: "internal",
  is_default: true,
  created_at: "2026-12-05T10:00:00Z",
  updated_at: "2026-12-05T10:00:00Z",
};

export function testOrganization(permissions: string[]): OrganizationDetail {
  return {
    id: ORG_ID,
    name: "Acme",
    slug: "acme",
    status: "active",
    created_at: "2026-12-05T10:00:00Z",
    updated_at: "2026-12-05T10:00:00Z",
    my_roles: [],
    my_permissions: permissions,
    member_count: 1,
    workspace_count: 1,
  };
}

/** The value OrgLayout would provide, for rendering organization pages in isolation. */
export function orgContextValue(
  permissions: string[],
  workspaces: Workspace[] = [testWorkspace],
): OrgContextValue {
  const organization = testOrganization(permissions);
  const held = new Set(permissions);
  return {
    organization,
    workspaces,
    currentWorkspace: workspaces[0] ?? null,
    can: (permission) => held.has(permission),
    orgPath: (suffix = "") => `/o/${organization.slug}${suffix ? `/${suffix}` : ""}`,
    workspacePath: (workspace) => `/o/${organization.slug}/w/${workspace.slug}/overview`,
  };
}

/** Render an organization page at `initialPath`, matched by `path`, inside a fake OrgContext. */
export function renderOrgRoute(
  element: React.ReactElement,
  { path, initialPath, permissions }: { path: string; initialPath: string; permissions: string[] },
) {
  const value = orgContextValue(permissions);
  return renderRoutes(
    [{ path, element: <OrgContext.Provider value={value}>{element}</OrgContext.Provider> }],
    initialPath,
  );
}
