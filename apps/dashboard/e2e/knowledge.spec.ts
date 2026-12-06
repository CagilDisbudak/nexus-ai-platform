import { expect, test } from "@playwright/test";

// Registration is rate limited per client IP; each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

/** The policy used by the knowledge engine's own tests (services/knowledge-engine/tests/conftest.py). */
const POLICY = `# Customer refund policy

Refunds are issued within 14 days after the returned item arrives at our warehouse.
Store credit is available immediately for returns without a receipt.

## Card limits

Business accounts have a daily card limit of 5,000 EUR. Personal accounts have a daily card limit of 1,500 EUR.

## Office

The cafeteria serves vegetarian lunch every Wednesday.
`;

// Ingestion runs the real embedding model in the Compose worker; the first document can take a while.
test.setTimeout(4 * 60_000);

test("create a knowledge base, upload a document, and get cited answers or an explicit lack of evidence", async ({
  page,
}) => {
  const stamp = Date.now().toString();

  await page.goto("/register");
  await page.getByLabel("Full name").fill("Knowledge Tester");
  await page.getByLabel("Work email").fill(`e2e-knowledge-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E Knowledge ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/e2e-knowledge-${stamp}/w/default/overview$`));

  const nav = page.getByRole("navigation", { name: "Main" });
  await nav.getByRole("link", { name: "Knowledge" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Knowledge" })).toBeVisible();
  await expect(page.getByText("No knowledge bases yet")).toBeVisible();

  await page.getByRole("button", { name: "Create knowledge base" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Create knowledge base" });
  await dialog.getByLabel("Name").fill("Customer policies");
  await dialog.getByRole("combobox", { name: "Chunking strategy" }).click();
  await page.getByRole("option", { name: "Markdown headings" }).click();
  await expect(dialog.getByLabel("Chunk size (characters)")).toHaveValue("1200");
  await dialog.getByRole("button", { name: "Create knowledge base" }).click();
  await expect(dialog).toBeHidden();

  await page.getByRole("link", { name: "Customer policies" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Customer policies" })).toBeVisible();
  await page.getByLabel("Choose files to upload").setInputFiles({
    name: "refund-policy.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(POLICY),
  });
  await expect(page.getByRole("list", { name: "Uploads" })).toContainText(
    "Uploaded; ingestion has started.",
  );
  const row = page.getByRole("row").filter({ hasText: "refund-policy.md" });
  await expect(row).toContainText("Ready", { timeout: 180_000 });
  await expect(row).toContainText("3"); // one chunk per heading section

  // Ask in extractive mode: quoted passages with citations, no model involved.
  await page.getByRole("link", { name: "Ask" }).click();
  await page.getByRole("button", { name: "Extractive" }).click();
  const question = page.getByLabel("Question");
  await question.fill("How long until I get my money back for a return?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const answer = page.getByRole("article", { name: "Knowledge answer" });
  await expect(answer).toBeVisible();
  const first = answer.getByTestId("citation-1");
  await expect(first).toContainText("refund-policy.md");
  await expect(first).toContainText("within 14 days");
  await expect(answer.getByText("Extractive · no model")).toBeVisible();

  await question.fill("Who won the football world cup in 2018?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByText("Not enough evidence to answer")).toBeVisible();
  await expect(
    page.getByRole("article", { name: "Knowledge answer" }).getByTestId("citation-1"),
  ).toHaveCount(0);
});
