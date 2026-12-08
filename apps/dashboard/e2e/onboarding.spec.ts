import { expect, test } from "@playwright/test";

// Registration is rate limited per client IP (default 5 per hour); each run registers one account.
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

test("register, create an organization, open its default workspace, and sign out", async ({
  page,
}) => {
  const stamp = Date.now().toString();
  const email = `e2e-${stamp}@example.com`;
  const organizationName = `E2E Org ${stamp}`;

  await page.goto("/register");
  await page.getByLabel("Full name").fill("End To End");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page.getByRole("heading", { name: "Create your organization" })).toBeVisible();
  await page.getByLabel("Organization name").fill(organizationName);
  await page.getByRole("button", { name: "Create organization" }).click();

  await expect(page).toHaveURL(new RegExp(`/o/e2e-org-${stamp}/w/default/overview$`));
  // The overview greets the user by first name ("Good morning, End.").
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/, End\.$/);
  await expect(page.getByText("Getting started")).toBeVisible();

  await page.getByRole("link", { name: "Team members" }).click();
  const row = page.getByRole("row").filter({ hasText: email });
  await expect(row).toContainText("Organization Administrator");

  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);

  // The server-side session was revoked: a reload cannot restore it from the refresh cookie.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Sign in to NexusAI" })).toBeVisible();
});
