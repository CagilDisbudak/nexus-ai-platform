import {
  GaugeIcon,
  BarChart3Icon,
  BotIcon,
  BotMessageSquareIcon,
  BrainIcon,
  Building2Icon,
  BoxesIcon,
  CpuIcon,
  FolderGit2Icon,
  KeyRoundIcon,
  LibraryBigIcon,
  LayoutDashboardIcon,
  ListTreeIcon,
  LockKeyholeIcon,
  type LucideIcon,
  MessageSquareTextIcon,
  PlugIcon,
  PuzzleIcon,
  ScrollTextIcon,
  ShieldCheckIcon,
  StampIcon,
  ToggleLeftIcon,
  UsersIcon,
  WorkflowIcon,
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

/**
 * Only implemented modules appear, and only when the caller holds the permission they need (the backend
 * still enforces every request). `workspacePermissions` are the caller's permissions in the current
 * workspace, which can exceed organization-wide ones for workspace-scoped roles.
 */
export function buildNavigation(
  org: OrgContextValue,
  workspacePermissions: ReadonlySet<string> = new Set(),
  /** Feature flags in effect for the current workspace (ADR-0039); a missing key counts as on. */
  features: ReadonlyMap<string, boolean> = new Map(),
): NavSection[] {
  const on = (key: string) => features.get(key) !== false;
  const workspace = org.currentWorkspace;
  const overview = workspace ? org.workspacePath(workspace) : org.orgPath();
  const intelligence: NavItem[] = [];
  if (org.can("model:read"))
    intelligence.push({
      label: "Model providers",
      icon: CpuIcon,
      to: org.orgPath("model-providers"),
    });
  if (workspace && (workspacePermissions.has("model:invoke") || org.can("model:invoke")))
    intelligence.push({
      label: "Playground",
      icon: MessageSquareTextIcon,
      to: org.orgPath(`w/${workspace.slug}/playground`),
    });
  if (
    workspace &&
    (workspacePermissions.has("knowledge:read") ||
      workspacePermissions.has("knowledge:query") ||
      org.can("knowledge:read"))
  )
    intelligence.push({
      label: "Knowledge",
      icon: LibraryBigIcon,
      to: org.orgPath(`w/${workspace.slug}/knowledge`),
    });
  if (
    workspace &&
    on("evaluations") &&
    (workspacePermissions.has("evaluation:read") || org.can("evaluation:read"))
  )
    intelligence.push({
      label: "Evaluations",
      icon: GaugeIcon,
      to: org.orgPath(`w/${workspace.slug}/evaluations`),
    });
  if (workspace && (workspacePermissions.has("repository:read") || org.can("repository:read")))
    intelligence.push({
      label: "Repositories",
      icon: FolderGit2Icon,
      to: org.orgPath(`w/${workspace.slug}/repositories`),
    });
  if (workspace && (workspacePermissions.has("agent:read") || org.can("agent:read")))
    intelligence.push(
      { label: "Agents", icon: BotIcon, to: org.orgPath(`w/${workspace.slug}/agents`) },
      {
        label: "Executions",
        icon: ListTreeIcon,
        to: org.orgPath(`w/${workspace.slug}/executions`),
      },
      { label: "Skills", icon: PuzzleIcon, to: org.orgPath(`w/${workspace.slug}/skills`) },
    );
  if (workspace && (workspacePermissions.has("memory:read") || org.can("memory:read")))
    intelligence.push({
      label: "Memory",
      icon: BrainIcon,
      to: org.orgPath(`w/${workspace.slug}/memory`),
    });
  if (
    workspace &&
    on("workflows") &&
    (workspacePermissions.has("workflow:read") || org.can("workflow:read"))
  )
    intelligence.push({
      label: "Workflows",
      icon: WorkflowIcon,
      to: org.orgPath(`w/${workspace.slug}/workflows`),
    });
  if (workspace && (workspacePermissions.has("integration:read") || org.can("integration:read")))
    intelligence.push({
      label: "Integrations",
      icon: PlugIcon,
      to: org.orgPath(`w/${workspace.slug}/integrations`),
    });
  // The queue spans workspaces; organization-wide roles show up in `org.can`, workspace roles in the
  // current workspace's permissions (the API filters requests to workspaces with approval:read).
  const governance: NavItem[] = [];
  if (org.can("approval:read") || workspacePermissions.has("approval:read"))
    governance.push({ label: "Approvals", icon: StampIcon, to: org.orgPath("approvals") });
  const monitoring: NavItem[] = [
    { label: "Audit log", icon: ScrollTextIcon, to: org.orgPath("audit") },
  ];
  if (org.can("usage:read"))
    monitoring.push({ label: "LLM usage", icon: BarChart3Icon, to: org.orgPath("llm-usage") });

  const sections: NavSection[] = [
    {
      title: "Workspace",
      items: [
        { label: "Overview", icon: LayoutDashboardIcon, to: overview },
        { label: "Workspaces", icon: BoxesIcon, to: org.orgPath("workspaces") },
        { label: "Team members", icon: UsersIcon, to: org.orgPath("members") },
      ],
    },
  ];
  if (intelligence.length > 0)
    sections.push({ title: "Artificial Intelligence", items: intelligence });
  if (governance.length > 0) sections.push({ title: "Governance", items: governance });
  const settings: NavItem[] = [
    { label: "Organization", icon: Building2Icon, to: org.orgPath("settings/organization") },
    { label: "Roles & permissions", icon: ShieldCheckIcon, to: org.orgPath("settings/roles") },
    { label: "API keys", icon: KeyRoundIcon, to: org.orgPath("settings/api-keys") },
  ];
  if (org.can("service_account:read"))
    settings.push({
      label: "Service accounts",
      icon: BotMessageSquareIcon,
      to: org.orgPath("settings/service-accounts"),
    });
  settings.push({
    label: "Feature flags",
    icon: ToggleLeftIcon,
    to: org.orgPath("settings/feature-flags"),
  });
  settings.push({ label: "Security", icon: LockKeyholeIcon, to: org.orgPath("settings/security") });
  sections.push({ title: "Monitoring", items: monitoring }, { title: "Settings", items: settings });
  return sections;
}
