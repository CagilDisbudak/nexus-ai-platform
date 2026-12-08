import { expect, test } from "@playwright/test";

import { openArea, openModule } from "./support/navigation";

// Needs the enterprise profile (`make up-enterprise`): the workflow bridge (Flowable), worker, and Kafka.
// CI starts only the core profile, so this spec runs only when NEXUS_E2E_ENTERPRISE=1.
test.skip(
  !process.env.NEXUS_E2E_ENTERPRISE,
  "Set NEXUS_E2E_ENTERPRISE=1 with the enterprise profile running (make up-enterprise).",
);
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

test.setTimeout(4 * 60_000);

test("edit, validate, publish, and run a workflow; feature flags hide the module", async ({
  page,
}) => {
  const stamp = Date.now().toString();
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Workflow Builder");
  await page.getByLabel("Work email").fill(`e2e-wf-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E WF ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-wf-${stamp}/w/default/overview$`));
  const nav = page.getByRole("navigation", { name: "Main" });

  await openModule(page, "Workflows");
  await expect(page.getByRole("heading", { level: 1, name: "Workflows" })).toBeVisible();
  await expect(page.getByText("No workflows yet")).toBeVisible();
  await page.getByRole("button", { name: "New workflow" }).click();
  const dialog = page.getByRole("dialog", { name: "New workflow" });
  await dialog.getByLabel("Name").fill("Hello workflow");
  await dialog.getByRole("radio", { name: /Blank canvas/ }).check();
  await dialog.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Hello workflow" })).toBeVisible();
  await expect(page.getByText("The workflow is valid and can be published.")).toBeVisible();

  // An unconnected node is reported after saving; removing it makes the workflow valid again.
  const library = page.getByRole("navigation", { name: "Node library" });
  await library.getByRole("button", { name: "Delay" }).click();
  await page.getByLabel("Duration").fill("PT1S");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("list", { name: "Problems" })).toBeVisible();
  await page.getByRole("button", { name: "Remove node" }).click();
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("The workflow is valid and can be published.")).toBeVisible();

  // Publishing deploys BPMN to Flowable; the version shows the diagram drawn by bpmn-js.
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published v1")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: /Versions/ }).click();
  await expect(page.locator(".bpmn-viewer svg").first()).toBeVisible({ timeout: 30_000 });

  // A run starts with an idempotency key and completes in the engine.
  await page.getByRole("button", { name: "Run" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Start run" }).click();
  await expect(page).toHaveURL(/\/workflow-runs\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Completed")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("list", { name: "Activities" })).toContainText("startEvent");

  // Turning the module off for the organization hides it.
  await openModule(page, "Feature flags");
  await expect(page.getByRole("heading", { level: 1, name: "Feature flags" })).toBeVisible();
  // The checkbox reflects the saved value, so it changes once the server has stored it.
  const workflowsFlag = page.getByRole("checkbox", { name: "workflows for the organization" });
  await workflowsFlag.click();
  await expect(workflowsFlag).not.toBeChecked();
  await openArea(page, "Workflows");
  await expect(nav.getByRole("link", { name: "Workflows", exact: true })).toBeHidden({
    timeout: 10_000,
  });
  await openModule(page, "Feature flags");
  await workflowsFlag.click();
  await expect(workflowsFlag).toBeChecked();
  await openArea(page, "Workflows");
  await expect(nav.getByRole("link", { name: "Workflows", exact: true })).toBeVisible({
    timeout: 10_000,
  });
});
