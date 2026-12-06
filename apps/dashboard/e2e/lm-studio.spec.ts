import { expect, test } from "@playwright/test";

/**
 * Phase 2 acceptance criterion 1 against a real local model. Opt-in: it needs LM Studio on the host.
 *
 *   lms server start && lms load qwen/qwen3.6-35b-a3b
 *   NEXUS_E2E_LM_STUDIO_URL=http://host.docker.internal:1234/v1 \
 *   NEXUS_E2E_LM_STUDIO_MODEL=qwen/qwen3.6-35b-a3b \
 *   pnpm --dir apps/dashboard test:e2e lm-studio
 *
 * The gateway container resolves the URL, so it uses host.docker.internal rather than localhost.
 */
const LM_STUDIO_URL = process.env.NEXUS_E2E_LM_STUDIO_URL ?? "";
const LM_STUDIO_MODEL = process.env.NEXUS_E2E_LM_STUDIO_MODEL ?? "";
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

test.skip(
  !LM_STUDIO_URL || !LM_STUDIO_MODEL,
  "Set NEXUS_E2E_LM_STUDIO_URL and NEXUS_E2E_LM_STUDIO_MODEL to run against LM Studio.",
);
// Local inference on a developer machine can take a while before the first token.
test.setTimeout(5 * 60_000);

test("configure an LM Studio model in the dashboard, stream a real answer, and inspect its usage and estimated cost", async ({
  page,
}) => {
  const stamp = Date.now().toString();

  await page.goto("/register");
  await page.getByLabel("Full name").fill("Local Model Tester");
  await page.getByLabel("Work email").fill(`e2e-lmstudio-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E LM Studio ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-lm-studio-${stamp}/w/default/overview$`));
  const nav = page.getByRole("navigation", { name: "Main" });

  // Configure the provider through the dashboard.
  await nav.getByRole("link", { name: "Model providers" }).click();
  await page.getByRole("button", { name: "Add provider" }).first().click();
  const providerDialog = page.getByRole("dialog", { name: "Add model provider" });
  await providerDialog.getByRole("combobox", { name: "Provider type" }).click();
  await page.getByRole("option", { name: "LM Studio", exact: true }).click();
  await providerDialog.getByLabel("Name").fill("LM Studio");
  await providerDialog.getByLabel("Base URL").fill(LM_STUDIO_URL);
  await providerDialog.getByRole("button", { name: "Add provider" }).click();
  await expect(providerDialog).toBeHidden();

  // Discover the model on the LM Studio server and add it with an operational cost estimate.
  await page.getByRole("button", { name: "Discover models" }).click();
  const discovery = page.getByRole("dialog", { name: "Models on LM Studio" });
  await discovery.getByRole("button", { name: `Add model ${LM_STUDIO_MODEL}` }).click();
  const modelDialog = page.getByRole("dialog", { name: "Add model" });
  const alias = await modelDialog.getByLabel("Alias").inputValue();
  expect(alias).not.toBe("");
  await modelDialog.getByLabel("Input", { exact: true }).fill("0.20");
  await modelDialog.getByLabel("Output", { exact: true }).fill("0.60");
  await modelDialog.getByRole("button", { name: "Add model" }).click();
  await expect(modelDialog).toBeHidden();
  await expect(page.getByRole("row").filter({ hasText: alias })).toContainText(
    "Operational estimate",
  );

  // Send a real request from the Playground and watch it stream.
  await nav.getByRole("link", { name: "Playground" }).click();
  await page.getByRole("combobox", { name: "Model" }).click();
  await page.getByRole("option", { name: alias, exact: true }).click();
  await page.getByRole("combobox", { name: "Reasoning" }).click();
  await page.getByRole("option", { name: "Off", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Message" })
    .fill("In one sentence: what does a circuit breaker do in a distributed system?");
  await page.getByRole("button", { name: "Send" }).click();

  const answer = page.getByRole("article", { name: "Assistant response" });
  await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 4 * 60_000 });
  const content = answer.getByTestId("assistant-content");
  await expect(content).not.toBeEmpty();
  expect(await content.textContent()).not.toContain("[Simulated]");
  await expect(answer.getByText("Simulated — no AI inference")).toHaveCount(0);
  await expect(answer.getByText(/^\d+ in · \d+ out/)).toBeVisible();
  await expect(answer.getByText("Operational estimate")).toBeVisible();
  await expect(answer.getByText("Time to first token")).toBeVisible();

  // The request is recorded with its usage and labeled cost.
  await nav.getByRole("link", { name: "LLM usage" }).click();
  const usageRow = page.getByRole("row").filter({ hasText: alias }).filter({ hasText: "Streamed" });
  await expect(usageRow).toHaveCount(1);
  await expect(usageRow).toContainText("Succeeded");
  await expect(usageRow).toContainText("Operational estimate");
});
