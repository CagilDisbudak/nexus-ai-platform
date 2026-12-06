import { readFile } from "node:fs/promises";

import { expect, test } from "@playwright/test";

// Registration is rate limited per client IP; each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

const SKILL = `---
name: refund-answers
version: 1.0.0
description: Answer refund questions from the policy.
allowed_tools: [knowledge_search]
security_classification: internal
---
# Refund answers

Search the knowledge base for the refund policy and quote the relevant passage.
`;

test.setTimeout(3 * 60_000);

test("install agents and skills, manage memory, and follow a real execution to its terminal state", async ({
  page,
}) => {
  const stamp = Date.now().toString();

  await page.goto("/register");
  await page.getByLabel("Full name").fill("Agent Tester");
  await page.getByLabel("Work email").fill(`e2e-agents-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E Agents ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-agents-${stamp}/w/default/overview$`));

  const nav = page.getByRole("navigation", { name: "Main" });

  // Agents: the default Research and Supervisor agents.
  await nav.getByRole("link", { name: "Agents" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  await expect(page.getByText("No agents yet")).toBeVisible();
  await page.getByRole("button", { name: "Install default agents" }).first().click();
  await expect(page.getByRole("link", { name: "Research", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Supervisor", exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Supervisor", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Supervisor" })).toBeVisible();
  await expect(page.getByText("Delegate to agent").first()).toBeVisible();
  await expect(page.getByRole("list", { name: "Agent versions" })).toContainText("Version 1");

  // Skills: install one from the catalog, then validate and create one from a pasted SKILL.md.
  await nav.getByRole("link", { name: "Skills" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Skills" })).toBeVisible();
  await page.getByRole("tab", { name: "Catalog" }).click();
  await page.getByRole("button", { name: "Install rest-api-design" }).click();
  await expect(page.getByRole("article", { name: "rest-api-design" })).toContainText("Installed");

  await page.getByRole("button", { name: "Create skill" }).first().click();
  const skillDialog = page.getByRole("dialog", { name: "Create skill" });
  await skillDialog.getByLabel("SKILL.md").fill(SKILL);
  await skillDialog.getByRole("button", { name: "Validate" }).click();
  await expect(skillDialog.getByRole("status", { name: "Validation result" })).toContainText(
    "The package is valid.",
  );
  await skillDialog.getByRole("button", { name: "Create skill" }).click();
  await expect(skillDialog).toBeHidden();
  await page.getByRole("tab", { name: "Installed" }).click();
  await expect(page.getByRole("link", { name: "refund-answers" })).toBeVisible();
  await expect(page.getByRole("link", { name: "rest-api-design" })).toBeVisible();

  // Memory: a person's memory is approved immediately and can be exported.
  await nav.getByRole("link", { name: "Memory" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Memory" })).toBeVisible();
  await expect(page.getByText(/Nothing to review/)).toBeVisible();
  await page.getByRole("button", { name: "Add memory" }).click();
  const memoryDialog = page.getByRole("dialog", { name: "Add memory" });
  // A word-like tag: long plain numbers can resemble phone or card numbers to the personal-data guard.
  const tag = `ref${Number(stamp).toString(36)}`;
  const memory = `Refund answers must cite the refund policy (${tag}).`;
  await memoryDialog.getByLabel("Memory").fill(memory);
  await memoryDialog.getByRole("button", { name: "Save memory" }).click();
  await expect(memoryDialog).toBeHidden();
  await expect(page.getByRole("row", { name: new RegExp(tag) })).toContainText("Approved");

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("memory-default.json");
  const exported = JSON.parse(await readFile(await download.path(), "utf8")) as {
    memories: { content: string; status: string }[];
  };
  expect(exported.memories).toContainEqual(
    expect.objectContaining({ content: memory, status: "approved" }),
  );

  // Run the Research agent. This organization has no model provider, so the real gateway refuses the
  // model call and the execution must end FAILED with that reason, shown live in the timeline.
  await nav.getByRole("link", { name: "Agents" }).click();
  await page.getByRole("button", { name: "Run Research" }).click();
  const runDialog = page.getByRole("dialog", { name: "Run Research" });
  await runDialog.getByLabel("Task").fill("How long do refunds take?");
  await runDialog.getByRole("button", { name: "Run agent" }).click();
  await expect(page).toHaveURL(/\/w\/default\/executions\/[0-9a-f-]{36}$/);

  const timeline = page.getByRole("region", { name: "Execution timeline" });
  await expect(timeline.getByText("Timeline ended · Failed")).toBeVisible({ timeout: 90_000 });
  await expect(timeline.getByText(/Started research/)).toBeVisible();
  await expect(timeline.getByText("no_eligible_model").first()).toBeVisible();
  await expect(page.getByTestId("execution-error")).toContainText("no_eligible_model");
  await expect(page.getByTestId("execution-status").first()).toHaveText("Failed");
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();

  // The run appears in the executions list.
  await nav.getByRole("link", { name: "Executions" }).click();
  await expect(page.getByRole("row", { name: /How long do refunds take\?/ })).toContainText(
    "Failed",
  );
});
