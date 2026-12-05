import {
  Building2Icon,
  BoxesIcon,
  KeyRoundIcon,
  LayoutDashboardIcon,
  LockKeyholeIcon,
  type LucideIcon,
  ScrollTextIcon,
  ShieldCheckIcon,
  UsersIcon,
} from "lucide-react";

import type { OrgContextValue } from "@/features/organizations/org-context";

export interface NavItem {
  label: string;
  icon: LucideIcon;
  to: string;
}

export interface NavSection {
  title: string;
  items: NavItem[];
}

/** Only modules that are implemented appear here (Phase 1). */
export function buildNavigation(org: OrgContextValue): NavSection[] {
  const overview = org.currentWorkspace ? org.workspacePath(org.currentWorkspace) : org.orgPath();
  return [
    {
      title: "Workspace",
      items: [
        { label: "Overview", icon: LayoutDashboardIcon, to: overview },
        { label: "Workspaces", icon: BoxesIcon, to: org.orgPath("workspaces") },
        { label: "Team members", icon: UsersIcon, to: org.orgPath("members") },
      ],
    },
    {
      title: "Monitoring",
      items: [{ label: "Audit log", icon: ScrollTextIcon, to: org.orgPath("audit") }],
    },
    {
      title: "Settings",
      items: [
        { label: "Organization", icon: Building2Icon, to: org.orgPath("settings/organization") },
        { label: "Roles & permissions", icon: ShieldCheckIcon, to: org.orgPath("settings/roles") },
        { label: "API keys", icon: KeyRoundIcon, to: org.orgPath("settings/api-keys") },
        { label: "Security", icon: LockKeyholeIcon, to: org.orgPath("settings/security") },
      ],
    },
  ];
}
