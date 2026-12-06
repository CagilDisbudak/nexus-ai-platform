import { expect, test } from "@playwright/test";

// Registration is rate limited per client IP; each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

test("add a simulated provider and model, stream a Playground message, and find it in LLM usage", async ({
  page,
}) => {
  const stamp = Date.now().toString();
  const prompt = `Hello from the end-to-end test ${stamp}`;

  await page.goto("/register");
  await page.getByLabel("Full name").fill("Gateway Tester");
  await page.getByLabel("Work email").fill(`e2e-llm-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E LLM ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-llm-${stamp}/w/default/overview$`));
  await expect(page.getByText("AI gateway")).toBeVisible();

  const nav = page.getByRole("navigation", { name: "Main" });

  // Model providers: a deterministic provider, slowed down so streaming is observable.
  await nav.getByRole("link", { name: "Model providers" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Model providers" })).toBeVisible();
  await expect(page.getByText("No model providers yet")).toBeVisible();
  await page.getByRole("button", { name: "Add provider" }).first().click();
  const providerDialog = page.getByRole("dialog", { name: "Add model provider" });
  await providerDialog.getByLabel("Name").fill("Simulated");
  await providerDialog.getByLabel("Stream chunk delay (ms)").fill("120");
  await providerDialog.getByRole("button", { name: "Add provider" }).click();
  await expect(providerDialog).toBeHidden();
  await expect(page.getByText("Deterministic (simulated)", { exact: true })).toBeVisible();

  // Discover its model and add it with the detected capabilities.
  await page.getByRole("button", { name: "Discover models" }).click();
  const discovery = page.getByRole("dialog", { name: "Models on Simulated" });
  await discovery.getByRole("button", { name: "Add model echo-1" }).click();
  const modelDialog = page.getByRole("dialog", { name: "Add model" });
  await expect(modelDialog.getByLabel("Alias")).toHaveValue("echo-1");
  await expect(modelDialog.getByLabel("Context window (tokens)")).toHaveValue("32768");
  await modelDialog.getByRole("button", { name: "Add model" }).click();
  await expect(modelDialog).toBeHidden();
  const modelRow = page.getByRole("row").filter({ hasText: "echo-1" });
  await expect(modelRow).toContainText("Tools");
  await expect(modelRow).toContainText("Not priced");

  // Playground: the answer streams in, labeled as simulated, with usage and timing.
  await nav.getByRole("link", { name: "Playground" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Playground" })).toBeVisible();
  await page.getByRole("textbox", { name: "Message" }).fill(prompt);
  await page.getByRole("button", { name: "Send" }).click();

  const answer = page.getByRole("article", { name: "Assistant response" });
  const content = answer.getByTestId("assistant-content");
  await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
  await expect(content).toContainText("[Simulated]");
  expect(await content.textContent()).not.toContain(prompt);
  await expect(answer.getByText("Simulated — no AI inference")).toBeVisible();
  await expect(content).toContainText(prompt);
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
  await expect(answer.getByText(/^\d+ in · \d+ out$/)).toBeVisible();
  await expect(answer.getByText("Estimated")).toBeVisible();
  await expect(answer.getByText("Time to first token")).toBeVisible();

  // LLM usage lists the streamed request.
  await nav.getByRole("link", { name: "LLM usage" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "LLM usage" })).toBeVisible();
  const usageRow = page
    .getByRole("row")
    .filter({ hasText: "echo-1" })
    .filter({ hasText: "Streamed" });
  await expect(usageRow).toHaveCount(1);
  await expect(usageRow).toContainText("Succeeded");
  await expect(usageRow).toContainText("Default");
});
