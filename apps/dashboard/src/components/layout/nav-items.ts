import {
  BarChart3Icon,
  BotIcon,
  BotMessageSquareIcon,
  BoxesIcon,
  BrainIcon,
  Building2Icon,
  CpuIcon,
  FolderGit2Icon,
  GaugeIcon,
  KeyRoundIcon,
  LayoutDashboardIcon,
  LibraryBigIcon,
  ListTreeIcon,
  LockKeyholeIcon,
  type LucideIcon,
  MessageSquareTextIcon,
  PlugIcon,
  PuzzleIcon,
  ScrollTextIcon,
  Settings2Icon,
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
  /** Other path prefixes owned by this item, such as detail pages outside its own path. */
  also?: string[];
}

export type AreaKey =
  "workspace" | "agents" | "workflows" | "knowledge" | "models" | "governance" | "settings";

/** A rail entry and the items its contextual sub-navigation lists. */
export interface NavArea {
  key: AreaKey;
  title: string;
  icon: LucideIcon;
  items: NavItem[];
}

/**
 * Only implemented modules appear, and only when the caller holds the permission they need (the backend
 * still enforces every request). `workspacePermissions` are the caller's permissions in the current
 * workspace, which can exceed organization-wide ones for workspace-scoped roles. Areas without any
 * visible item are left out.
 */
export function buildNavigation(
  org: OrgContextValue,
  workspacePermissions: ReadonlySet<string> = new Set(),
  /** Feature flags in effect for the current workspace (ADR-0039); a missing key counts as on. */
  features: ReadonlyMap<string, boolean> = new Map(),
): NavArea[] {
  const on = (key: string) => features.get(key) !== false;
  const has = (permission: string) => workspacePermissions.has(permission) || org.can(permission);
  const workspace = org.currentWorkspace;
  const ws = (suffix: string) => org.orgPath(`w/${workspace?.slug ?? ""}/${suffix}`);

  const home: NavItem[] = [
    {
      label: "Overview",
      icon: LayoutDashboardIcon,
      to: workspace ? org.workspacePath(workspace) : org.orgPath(),
    },
    { label: "Workspaces", icon: BoxesIcon, to: org.orgPath("workspaces") },
    { label: "Team members", icon: UsersIcon, to: org.orgPath("members") },
  ];

  const agents: NavItem[] = [];
  if (workspace && has("agent:read"))
    agents.push(
      { label: "Agents", icon: BotIcon, to: ws("agents") },
      { label: "Executions", icon: ListTreeIcon, to: ws("executions") },
      { label: "Skills", icon: PuzzleIcon, to: ws("skills") },
    );
  if (workspace && has("memory:read"))
    agents.push({ label: "Memory", icon: BrainIcon, to: ws("memory") });

  const workflows: NavItem[] = [];
  if (workspace && on("workflows") && has("workflow:read"))
    workflows.push({
      label: "Workflows",
      icon: WorkflowIcon,
      to: ws("workflows"),
      also: [ws("workflow-runs")],
    });
  if (workspace && has("integration:read"))
    workflows.push({ label: "Integrations", icon: PlugIcon, to: ws("integrations") });

  const knowledge: NavItem[] = [];
  if (workspace && (workspacePermissions.has("knowledge:query") || has("knowledge:read")))
    knowledge.push({ label: "Knowledge", icon: LibraryBigIcon, to: ws("knowledge") });
  if (workspace && on("evaluations") && has("evaluation:read"))
    knowledge.push({ label: "Evaluations", icon: GaugeIcon, to: ws("evaluations") });
  if (workspace && has("repository:read"))
    knowledge.push({ label: "Repositories", icon: FolderGit2Icon, to: ws("repositories") });

  const models: NavItem[] = [];
  if (org.can("model:read"))
    models.push({ label: "Model providers", icon: CpuIcon, to: org.orgPath("model-providers") });
  if (workspace && has("model:invoke"))
    models.push({ label: "Playground", icon: MessageSquareTextIcon, to: ws("playground") });
  if (org.can("usage:read"))
    models.push({ label: "LLM usage", icon: BarChart3Icon, to: org.orgPath("llm-usage") });

  // The approval queue spans workspaces; organization-wide roles show up in `org.can`, workspace roles
  // in the current workspace's permissions (the API filters requests to workspaces with approval:read).
  const governance: NavItem[] = [];
  if (has("approval:read"))
    governance.push({ label: "Approvals", icon: StampIcon, to: org.orgPath("approvals") });
  governance.push({ label: "Audit log", icon: ScrollTextIcon, to: org.orgPath("audit") });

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
  settings.push(
    { label: "Feature flags", icon: ToggleLeftIcon, to: org.orgPath("settings/feature-flags") },
    { label: "Security", icon: LockKeyholeIcon, to: org.orgPath("settings/security") },
  );

  const areas: NavArea[] = [
    { key: "workspace", title: "Workspace", icon: LayoutDashboardIcon, items: home },
    { key: "agents", title: "Agents", icon: BotIcon, items: agents },
    { key: "workflows", title: "Workflows", icon: WorkflowIcon, items: workflows },
    { key: "knowledge", title: "Knowledge", icon: LibraryBigIcon, items: knowledge },
    { key: "models", title: "Models", icon: CpuIcon, items: models },
    { key: "governance", title: "Governance", icon: StampIcon, items: governance },
    { key: "settings", title: "Settings", icon: Settings2Icon, items: settings },
  ];
  return areas.filter((area) => area.items.length > 0);
}

function matches(pathname: string, to: string): boolean {
  return pathname === to || pathname.startsWith(`${to}/`);
}

/**
 * The area and item that own a path: the longest matching item link wins, so detail pages
 * (`…/executions/:id`) light up their list. Paths outside every item fall back to the first area.
 */
export function findActive(
  areas: readonly NavArea[],
  pathname: string,
): { area: NavArea | undefined; item: NavItem | undefined } {
  let best: { area: NavArea; item: NavItem; length: number } | undefined;
  for (const area of areas)
    for (const item of area.items)
      for (const to of [item.to, ...(item.also ?? [])])
        if (matches(pathname, to) && (!best || to.length > best.length))
          best = { area, item, length: to.length };
  // Workspace-level paths that are not items (e.g. …/w/default/overview) still belong to the home area.
  return best ?? { area: areas[0], item: undefined };
}
