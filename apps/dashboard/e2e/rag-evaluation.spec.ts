import { readFile } from "node:fs/promises";

import { expect, test } from "@playwright/test";

// Registration is rate limited per client IP; each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

// The sample's 10 documents are ingested with the real embedding model in the Compose worker.
test.setTimeout(8 * 60_000);

test("install the benchmark, evaluate retrieval strategies, export the results, and compare strategies in the playground", async ({
  page,
}) => {
  const stamp = Date.now().toString();
  await page.goto("/register");
  await page.getByLabel("Full name").fill("RAG Evaluator");
  await page.getByLabel("Work email").fill(`e2e-rag-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E RAG ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-rag-${stamp}/w/default/overview$`));
  const nav = page.getByRole("navigation", { name: "Main" });

  // The bundled benchmark: a knowledge base of synthetic policies and 30 labeled questions.
  await nav.getByRole("link", { name: "Evaluations" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Evaluations" })).toBeVisible();
  await page.getByRole("button", { name: "Install the banking policies sample" }).click();
  await expect(page.getByRole("list", { name: "Datasets" })).toContainText("30 items");

  // Wait until every document is ingested, so the run sees the whole corpus.
  const evaluationsUrl = page.url();
  const knowledgeUrl = evaluationsUrl.replace(/\/evaluations$/, "/knowledge");
  await page.goto(knowledgeUrl);
  const documents = page.locator("dd", { hasText: "/ 10 ready" });
  await expect(async () => {
    await page.reload();
    await expect(documents).toHaveText(/^10\s*\/ 10 ready$/, { timeout: 2_000 });
  }).toPass({ timeout: 5 * 60_000, intervals: [3_000] });

  // A run over every strategy that can run without a model in this deployment (at least four with the
  // enterprise profile: classic, reranking, hybrid, GraphRAG).
  await page.goto(evaluationsUrl);
  const form = page.getByRole("form", { name: "New evaluation run" });
  const optional = ["Hybrid", "GraphRAG"];
  const enabled: string[] = [];
  for (const label of optional) {
    const box = form.getByLabel(label, { exact: true });
    if (await box.isEnabled()) {
      await box.click();
      enabled.push(label);
    }
  }
  await form.getByRole("button", { name: "Start run" }).click();
  await expect(page).toHaveURL(/\/evaluations\/runs\//);
  await expect(page.getByText("Completed", { exact: true })).toBeVisible({ timeout: 3 * 60_000 });
  const summary = page.getByRole("table", { name: "Strategy summary" });
  for (const label of ["Classic", "Reranking", ...enabled])
    await expect(summary.getByRole("row", { name: new RegExp(label) })).toBeVisible();
  await expect(page.getByLabel("Progress")).toContainText(", 0 errors of");

  // The JSON export carries the same summary the page shows.
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "JSON" }).click();
  const download = await downloading;
  const exported = JSON.parse(await readFile(await download.path(), "utf-8")) as {
    summary: { strategies: { strategy: string; ok: number }[] };
    results: unknown[];
  };
  expect(exported.summary.strategies.map((entry) => entry.ok)).toEqual(
    exported.summary.strategies.map(() => 30),
  );
  expect(exported.results).toHaveLength(30 * exported.summary.strategies.length);

  // Per-item drill-down with relevance marks.
  await page
    .getByRole("button", { name: /What is/ })
    .first()
    .click();
  await expect(page.getByText(/Relevant documents:/).first()).toBeVisible();

  // One question, several strategies side by side.
  await page.goto(`${knowledgeUrl}?tab=compare`);
  await page
    .getByLabel("Question")
    .fill("Who approves an increase of a daily transaction limit cap?");
  await page.getByRole("button", { name: /Compare 2 strategies/ }).click();
  for (const key of ["classic", "rerank"]) {
    const column = page.getByTestId(`strategy-${key}`);
    await expect(column).toContainText("Answered", { timeout: 60_000 });
    await expect(column).toContainText("retrieval");
    await expect(column).toContainText("Passages");
  }
});
