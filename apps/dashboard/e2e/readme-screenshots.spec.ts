import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * Regenerates the README screenshots from the real application (no mockups):
 *   make up && NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots
 * Data is created through the public API with synthetic people and organizations.
 */
test.skip(
  !process.env.NEXUS_CAPTURE_SCREENSHOTS,
  "Set NEXUS_CAPTURE_SCREENSHOTS=1 to capture screenshots.",
);
test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "dark" });

const OUTPUT_DIR = fileURLToPath(new URL("../../../docs/assets/screenshots/", import.meta.url));
const PASSWORD = "Correct-Horse-Battery-Staple-2026";

interface TokenBody {
  access_token: string;
}

async function register(
  api: APIRequestContext,
  email: string,
  displayName: string,
): Promise<string> {
  const response = await api.post("/api/v1/auth/register", {
    data: { email, password: PASSWORD, display_name: displayName },
  });
  expect(response.status(), await response.text()).toBe(201);
  return ((await response.json()) as TokenBody).access_token;
}

async function post<T>(
  api: APIRequestContext,
  token: string,
  path: string,
  data: unknown,
): Promise<T> {
  const response = await api.post(path, { data, headers: { Authorization: `Bearer ${token}` } });
  expect(response.ok(), `${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()) as T;
}

async function capture(page: Page, name: string): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUTPUT_DIR}${name}.png` });
}

test("capture README screenshots", async ({ page, baseURL }) => {
  mkdirSync(OUTPUT_DIR, { recursive: true });
  const stamp = Date.now().toString(36);
  const teammates = await request.newContext({ baseURL });

  await page.goto("/login");
  await capture(page, "01-sign-in");

  // The administrator registers through the browser context so the refresh cookie belongs to the page.
  const adminEmail = `maya.chen.${stamp}@example.com`;
  const token = await register(page.request, adminEmail, "Maya Chen");
  const org = await post<{ id: string; slug: string }>(
    page.request,
    token,
    "/api/v1/organizations",
    {
      name: "Acme Robotics",
    },
  );
  const workspaces = `/api/v1/organizations/${org.id}/workspaces`;
  const payments = await post<{ id: string }>(page.request, token, workspaces, {
    name: "Payments Platform",
    description: "Customer-facing payment APIs and their agents.",
    data_classification: "confidential",
  });
  await post(page.request, token, workspaces, {
    name: "Research Lab",
    description: "Experiments with restricted data.",
    data_classification: "restricted",
  });

  const people = [
    {
      name: "Daniel Okafor",
      key: "daniel.okafor",
      roles: [{ role: "developer", workspace_id: payments.id }],
    },
    { name: "Priya Raman", key: "priya.raman", roles: [{ role: "security_reviewer" }] },
    { name: "Lucas Moreau", key: "lucas.moreau", roles: [{ role: "auditor" }] },
  ];
  for (const person of people) {
    const email = `${person.key}.${stamp}@example.com`;
    await register(teammates, email, person.name);
    await post(page.request, token, `/api/v1/organizations/${org.id}/members`, {
      email,
      role_assignments: person.roles,
    });
  }
  await post(page.request, token, `/api/v1/organizations/${org.id}/api-keys`, {
    name: "ci-pipeline",
    scopes: ["organization:read", "workspace:read", "member:read"],
    expires_in_days: 90,
  });
  await teammates.dispose();

  await page.goto(`/o/${org.slug}/w/default/overview`);
  await expect(page.getByRole("heading", { level: 1, name: "Default" })).toBeVisible();
  await capture(page, "02-overview");

  await page.goto(`/o/${org.slug}/members`);
  await expect(page.getByText("Priya Raman")).toBeVisible();
  await capture(page, "03-team-members");

  await page.goto(`/o/${org.slug}/workspaces`);
  await expect(page.getByText("Payments Platform").first()).toBeVisible();
  await capture(page, "04-workspaces");

  await page.goto(`/o/${org.slug}/settings/roles`);
  await capture(page, "05-roles-and-permissions");

  await page.goto(`/o/${org.slug}/settings/api-keys`);
  await expect(page.getByText("ci-pipeline")).toBeVisible();
  await capture(page, "06-api-keys");

  await page.goto(`/o/${org.slug}/audit`);
  await expect(page.getByText("api_key.created").first()).toBeVisible();
  await capture(page, "07-audit-log");

  await page.goto(`/o/${org.slug}/settings/security`);
  await capture(page, "08-security");
});
