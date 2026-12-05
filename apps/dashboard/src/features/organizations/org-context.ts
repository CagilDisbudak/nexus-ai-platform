import { createContext, useContext } from "react";

import type { OrganizationDetail, Workspace } from "@/lib/api/types";

export interface OrgContextValue {
  organization: OrganizationDetail;
  workspaces: Workspace[];
  currentWorkspace: Workspace | null;
  can: (permission: string) => boolean;
  /** Path helper for organization-scoped routes, e.g. orgPath("members"). */
  orgPath: (suffix?: string) => string;
  workspacePath: (workspace: Workspace) => string;
}

export const OrgContext = createContext<OrgContextValue | null>(null);

export function useOrg(): OrgContextValue {
  const value = useContext(OrgContext);
  if (value === null) throw new Error("useOrg must be used inside an organization route.");
  return value;
}
