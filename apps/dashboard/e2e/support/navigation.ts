import type { Page } from "@playwright/test";

/**
 * The rail area that holds each module (ADR-0045). The sub-navigation ("Main") lists only the active
 * area's items, so tests pick the area first.
 */
const AREA_OF: Record<string, string> = {
  Overview: "Workspace",
  Workspaces: "Workspace",
  "Team members": "Workspace",
  Agents: "Agents",
  Executions: "Agents",
  Skills: "Agents",
  Memory: "Agents",
  Workflows: "Workflows",
  Integrations: "Workflows",
  Knowledge: "Knowledge",
  Evaluations: "Knowledge",
  Repositories: "Knowledge",
  "Model providers": "Models",
  Playground: "Models",
  "LLM usage": "Models",
  Approvals: "Governance",
  "Audit log": "Governance",
  Organization: "Settings",
  "Roles & permissions": "Settings",
  "API keys": "Settings",
  "Service accounts": "Settings",
  "Feature flags": "Settings",
  Security: "Settings",
};

/** Open a rail area. */
export async function openArea(page: Page, area: string): Promise<void> {
  await page
    .getByRole("navigation", { name: "Areas" })
    .getByRole("link", { name: area, exact: true })
    .click();
}

/** Open a module through the rail and the sub-navigation, the way a person would. */
export async function openModule(page: Page, label: string): Promise<void> {
  const area = AREA_OF[label];
  if (!area) throw new Error(`No rail area is known for "${label}".`);
  await openArea(page, area);
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: label, exact: true })
    .click();
}
