import { expect, type Page, test } from "@playwright/test";

// Registration is rate limited per client IP; each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

// Indexing runs the real parser and embedding model in the Compose worker; the first version can take a while.
test.setTimeout(5 * 60_000);

async function registerOrganization(page: Page, stamp: string): Promise<void> {
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Repository Tester");
  await page.getByLabel("Work email").fill(`e2e-repos-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E Repos ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-repos-${stamp}/w/default/overview$`));
}

test("connect the sample repository, explore it, and run the SDLC agents on it without a model", async ({
  page,
}) => {
  const stamp = Date.now().toString();
  await registerOrganization(page, stamp);
  const nav = page.getByRole("navigation", { name: "Main" });

  // Connect the bundled Banking API sample.
  await nav.getByRole("link", { name: "Repositories" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Repositories" })).toBeVisible();
  await expect(page.getByText("No repositories yet")).toBeVisible();
  await page.getByRole("button", { name: "Connect repository" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Connect repository" });
  await expect(dialog.getByRole("radio", { name: /Banking API \(sample\)/ })).toBeChecked();
  await expect(dialog.getByLabel("Name")).toHaveValue("banking-api");
  await dialog.getByRole("button", { name: "Connect repository" }).click();
  await expect(dialog).toBeHidden();

  // The detail page follows indexing until the version is ready.
  await expect(page).toHaveURL(/\/w\/default\/repositories\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1, name: /banking-api/ })).toBeVisible();
  await expect(page.getByTestId("repository-status").first()).toHaveText(/Ready/, {
    timeout: 4 * 60_000,
  });
  await expect(page.getByTestId("repository-counts").first()).toContainText("files");

  // Files: open a file in the read-only Monaco viewer (bundled locally, no CDN).
  const tree = page.getByRole("navigation", { name: "Repository files" });
  await tree.getByRole("button", { name: "services.py", exact: true }).click();
  await expect(page.getByTestId("open-file-path")).toHaveText("accounts/services.py");
  await expect(page.getByTestId("code-viewer").locator(".view-lines")).toContainText(
    "Business rules for accounts",
  );
  await expect(page.getByRole("list", { name: "Symbols" })).not.toBeEmpty();

  // Graph: React Flow renders the file-level graph.
  await page.getByRole("tab", { name: "Graph" }).click();
  await expect(page.getByTestId("graph-canvas")).toBeVisible();
  await expect(page.getByTestId("graph-node").first()).toBeVisible();
  expect(await page.getByTestId("graph-node").count()).toBeGreaterThan(1);
  await expect(page.getByRole("list", { name: "Legend" })).toContainText("Static (verified)");

  // Semantic code search.
  await page.getByRole("tab", { name: "Search" }).click();
  await page.getByLabel("Search code").fill("daily limit");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByTestId("search-result").first()).toBeVisible({ timeout: 30_000 });

  // Summary: endpoints and the analyzer's limitations.
  await page.getByRole("tab", { name: "Summary" }).click();
  const endpoints = page.getByRole("table", { name: "API endpoints" });
  await expect(endpoints).toBeVisible();
  expect(await endpoints.getByRole("row").count()).toBeGreaterThan(1);
  await expect(
    page.getByRole("list", { name: "Analysis limitations" }).getByRole("listitem").first(),
  ).toBeVisible();

  // Install the Agentic SDLC agents.
  await nav.getByRole("link", { name: "Agents" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  await page.getByRole("button", { name: "Install SDLC agents" }).first().click();
  await expect(page.getByRole("link", { name: "Agentic SDLC", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Developer", exact: true })).toBeVisible();

  // Run the SDLC lead on the sample. This organization has no model provider, so the real gateway
  // refuses the first model call and the execution ends FAILED with that reason.
  await page.getByRole("button", { name: "Run Agentic SDLC" }).click();
  const runDialog = page.getByRole("dialog", { name: "Run Agentic SDLC" });
  await expect(runDialog.getByLabel("Task")).toHaveValue(/daily transaction limit/);
  await expect(runDialog.getByRole("combobox", { name: "Repository" })).toHaveText("banking-api");
  await runDialog.getByRole("button", { name: "Run agent" }).click();
  await expect(page).toHaveURL(/\/w\/default\/executions\/[0-9a-f-]{36}$/);

  const timeline = page.getByRole("region", { name: "Execution timeline" });
  await expect(timeline.getByText("Timeline ended · Failed")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByTestId("execution-error")).toContainText("no_eligible_model");

  // The SDLC workspace: stages derived from what happened, and the factual report.
  const workspace = page.getByRole("region", { name: "SDLC workspace" });
  await expect(workspace).toBeVisible();
  await expect(workspace.getByRole("tab", { name: /Stages/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(workspace.getByTestId("sdlc-stage")).toHaveCount(12);
  await expect(workspace.getByTestId("sdlc-stage").first()).toHaveAttribute("data-state", "failed");
  await expect(workspace.getByRole("link", { name: "banking-api" })).toBeVisible();

  await workspace.getByRole("tab", { name: /Report/ }).click();
  await expect(workspace.getByLabel("Report totals")).toContainText("Model calls0");
  await expect(workspace.getByRole("table", { name: "Agents" })).toContainText("sdlc");
});
