import { mkdirSync, renameSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  type APIRequestContext,
  type Browser,
  expect,
  type Page,
  request,
  test,
} from "@playwright/test";

import { openArea } from "./support/navigation";

/**
 * Records the README animations from the real application (no mockups). Each flow runs in its own browser
 * context with video recording; `scripts/make-readme-gifs.sh` converts the videos to GIFs:
 *   make up && NEXUS_CAPTURE_GIFS=1 pnpm --dir apps/dashboard test:e2e readme-gifs
 *   scripts/make-readme-gifs.sh
 * Data is created through the public API with synthetic people and organizations. Model answers come from the
 * deterministic provider, which the dashboard labels as simulated.
 */
test.skip(!process.env.NEXUS_CAPTURE_GIFS, "Set NEXUS_CAPTURE_GIFS=1 to record the README GIFs.");
test.setTimeout(20 * 60_000);

const VIDEO_DIR = fileURLToPath(new URL("../../../docs/assets/gifs/raw/", import.meta.url));
const SIZE = { width: 1280, height: 800 };
const PASSWORD = "Correct-Horse-Battery-Staple-2026";
const ONLY = new Set(
  (process.env.NEXUS_GIF_ONLY ?? "")
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean),
);

const POLICY = `# Customer refund policy

Refunds are issued within 14 days after the returned item arrives at our warehouse.
Store credit is available immediately for returns without a receipt.

## Card limits

Business accounts have a daily card limit of 5,000 EUR. Personal accounts have a daily card limit of 1,500 EUR.
`;

interface Fixture {
  orgSlug: string;
  admin: string;
  reviewer: string;
  approvalId: string;
  repositoryId: string;
}

async function call<T>(
  api: APIRequestContext,
  token: string,
  method: "get" | "post" | "patch",
  path: string,
  data?: unknown,
): Promise<T> {
  const response = await api[method](path, { data, headers: { Authorization: `Bearer ${token}` } });
  expect(response.ok(), `${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()) as T;
}

async function register(api: APIRequestContext, email: string, name: string): Promise<string> {
  const response = await api.post("/api/v1/auth/register", {
    data: { email, password: PASSWORD, display_name: name },
  });
  expect(response.status(), await response.text()).toBe(201);
  return ((await response.json()) as { access_token: string }).access_token;
}

/** Creates the organization, data, and a pending approval that the recordings show. */
async function prepare(baseURL: string): Promise<Fixture> {
  const api = await request.newContext({ baseURL });
  const stamp = Date.now().toString(36);
  const admin = `maya.chen.${stamp}@example.com`;
  const reviewer = `priya.raman.${stamp}@example.com`;
  const token = await register(api, admin, "Maya Chen");
  const reviewerToken = await register(api, reviewer, "Priya Raman");
  const org = await call<{ id: string; slug: string }>(
    api,
    token,
    "post",
    "/api/v1/organizations",
    {
      name: "Acme Robotics",
    },
  );
  const orgApi = `/api/v1/organizations/${org.id}`;
  await call(api, token, "post", `${orgApi}/workspaces`, {
    name: "Payments Platform",
    description: "Customer-facing payment APIs and their agents.",
    data_classification: "confidential",
  });
  await call(api, token, "post", `${orgApi}/members`, {
    email: reviewer,
    role_assignments: [{ role: "security_reviewer" }],
  });
  const workspaces = await call<{ id: string; is_default: boolean }[]>(
    api,
    token,
    "get",
    `${orgApi}/workspaces`,
  );
  const workspaceId = workspaces.find((item) => item.is_default)?.id ?? "";

  const provider = await call<{ id: string }>(api, token, "post", `${orgApi}/model-providers`, {
    name: "Simulated",
    kind: "deterministic",
  });
  await call(api, token, "post", `${orgApi}/models`, {
    provider_id: provider.id,
    alias: "echo-1",
    provider_model: "echo-1",
    priority: 200,
  });
  await call(api, token, "post", `${orgApi}/budgets`, {
    scope: "organization",
    period: "monthly",
    limit_usd: "25",
  });
  for (const topic of ["refund policy", "card limits", "chargebacks"])
    await call(api, token, "post", "/api/v1/llm/chat/completions", {
      workspace_id: workspaceId,
      model: "echo-1",
      messages: [{ role: "user", content: `Summarize our ${topic}.` }],
      max_tokens: 128,
    });

  const base = await call<{ id: string }>(api, token, "post", "/api/v1/knowledge/bases", {
    workspace_id: workspaceId,
    name: "Customer policies",
    description: "Refunds and card limits for support agents.",
    chunking_strategy: "markdown",
  });
  const uploaded = await api.post(`/api/v1/knowledge/bases/${base.id}/documents`, {
    headers: { Authorization: `Bearer ${token}` },
    multipart: {
      file: { name: "refund-policy.md", mimeType: "text/markdown", buffer: Buffer.from(POLICY) },
      title: "Customer refund policy",
    },
  });
  expect(uploaded.status(), await uploaded.text()).toBe(201);

  const agentsApi = "/api/v1/agents";
  await call(api, token, "post", `${agentsApi}/defaults?workspace_id=${workspaceId}`, {});
  await call(
    api,
    token,
    "post",
    `${agentsApi}/skills/catalog/incident-analysis/install?workspace_id=${workspaceId}`,
    {},
  );

  const hub = "/api/v1/integrations";
  const server = await call<{ id: string }>(api, token, "post", `${hub}/servers`, {
    workspace_id: workspaceId,
    key: "desk",
    name: "Service desk (demo)",
    description: "Credential-free demonstration MCP server.",
    transport: "streamable_http",
    url: "http://mcp-demo-server:8000/mcp",
  });
  const tools = await call<{ id: string; name: string }[]>(
    api,
    token,
    "get",
    `${hub}/tools?workspace_id=${workspaceId}&server_id=${server.id}`,
  );
  for (const tool of tools.filter((t) => ["search_tickets", "notify_customer"].includes(t.name)))
    await call(api, token, "patch", `${hub}/tools/${tool.id}`, { enabled: true });
  const blocked = await api.post(`${hub}/tools/invoke`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      workspace_id: workspaceId,
      tool: "desk/notify_customer",
      arguments: { ticket_id: "SD-1001", message: "Your refund was issued today." },
      context: { evidence: "The customer asked for a status update twice." },
    },
  });
  expect(blocked.status(), await blocked.text()).toBe(409);
  const approvalId = ((await blocked.json()) as { approval: { id: string } }).approval.id;

  const repository = await call<{ repository: { id: string } }>(
    api,
    token,
    "post",
    "/api/v1/knowledge/repositories",
    {
      workspace_id: workspaceId,
      name: "banking-api",
      source: { type: "sample", name: "banking-api" },
    },
  );
  const repositoryId = repository.repository.id;
  await expect
    .poll(
      async () =>
        (
          await call<{ latest_version?: { status?: string } }>(
            api,
            token,
            "get",
            `/api/v1/knowledge/repositories/${repositoryId}`,
          )
        ).latest_version?.status,
      { timeout: 180_000 },
    )
    .toBe("ready");
  await expect
    .poll(
      async () =>
        (
          await call<{ ready_document_count: number }>(
            api,
            token,
            "get",
            `/api/v1/knowledge/bases/${base.id}`,
          )
        ).ready_document_count,
      { timeout: 180_000 },
    )
    .toBe(1);
  void reviewerToken;
  await api.dispose();
  return { orgSlug: org.slug, admin, reviewer, approvalId, repositoryId };
}

/** Records one flow as `<name>.webm`, starting from a signed-in session. */
async function record(
  browser: Browser,
  baseURL: string,
  name: string,
  email: string,
  flow: (page: Page) => Promise<void>,
): Promise<void> {
  if (ONLY.size > 0 && !ONLY.has(name)) return;
  const context = await browser.newContext({
    baseURL,
    viewport: SIZE,
    colorScheme: "dark",
    recordVideo: { dir: VIDEO_DIR, size: SIZE },
  });
  const page = await context.newPage();
  await page.goto("/login");
  await page.getByLabel("Email").pressSequentially(email, { delay: 15 });
  await page.getByLabel("Password").pressSequentially(PASSWORD, { delay: 15 });
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Areas" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1_200);
  await flow(page);
  await page.waitForTimeout(1_500);
  const video = page.video();
  await context.close();
  if (video) renameSync(await video.path(), `${VIDEO_DIR}${name}.webm`);
}

const pause = (page: Page, ms = 1_100) => page.waitForTimeout(ms);

test("record README GIFs", async ({ browser, baseURL }) => {
  mkdirSync(VIDEO_DIR, { recursive: true });
  const url = baseURL ?? "http://localhost:8300";
  const fx = await prepare(url);
  const ws = `/o/${fx.orgSlug}/w/default`;

  await record(browser, url, "01-tour", fx.admin, async (page) => {
    for (const area of ["Agents", "Knowledge", "Models", "Governance", "Settings", "Workspace"]) {
      await openArea(page, area);
      await page.waitForLoadState("networkidle");
      await pause(page);
    }
  });

  await record(browser, url, "02-command-palette", fx.admin, async (page) => {
    await page.keyboard.press("ControlOrMeta+k");
    await pause(page, 600);
    await page
      .getByPlaceholder("Search pages, workspaces, and preferences…")
      .pressSequentially("playground", { delay: 70 });
    await pause(page, 700);
    await page.keyboard.press("Enter");
    await page.getByRole("combobox", { name: "Model" }).click();
    await page.getByRole("option", { name: /^echo-1/ }).click();
    await page
      .getByRole("textbox", { name: "Message" })
      .fill("Why does tenant isolation matter for an enterprise AI platform?");
    await pause(page, 600);
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByText("Time to first token")).toBeVisible({ timeout: 60_000 });
  });

  await record(browser, url, "03-knowledge-answer", fx.admin, async (page) => {
    await page.goto(`${ws}/knowledge?tab=ask`);
    await page.getByRole("button", { name: "Extractive" }).click();
    await page
      .getByLabel("Question")
      .pressSequentially("How long does a refund take, and what is the business card limit?", {
        delay: 25,
      });
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const answer = page.getByRole("article", { name: "Knowledge answer" });
    await expect(answer).toBeVisible({ timeout: 120_000 });
    await answer.scrollIntoViewIfNeeded();
    await pause(page, 2_000);
  });

  await record(browser, url, "04-approval", fx.reviewer, async (page) => {
    await page.getByRole("link", { name: /Pending approvals/ }).click();
    await page.waitForLoadState("networkidle");
    await pause(page);
    await page.goto(`/o/${fx.orgSlug}/approvals/${fx.approvalId}`);
    await page.waitForLoadState("networkidle");
    await pause(page, 1_500);
    await page.getByRole("button", { name: "Approve" }).click();
    const dialog = page.getByRole("dialog", { name: "Approve this exact action?" });
    await dialog
      .getByLabel("Comment (optional)")
      .pressSequentially("Refund confirmed in the ledger.", { delay: 30 });
    await dialog.getByRole("button", { name: "Approve" }).click();
    await expect(page.getByTestId("approval-status")).toHaveText("Approved");
  });

  await record(browser, url, "05-code-intelligence", fx.admin, async (page) => {
    await page.goto(`${ws}/repositories/${fx.repositoryId}`);
    const files = page.getByRole("navigation", { name: "Repository files" });
    await files.getByRole("button", { name: "services.py", exact: true }).click();
    await expect(page.getByTestId("code-viewer").locator(".view-lines")).toContainText(
      "Business rules",
    );
    await pause(page, 1_500);
    await page.getByRole("tab", { name: "Graph" }).click();
    await expect(page.getByTestId("graph-node").first()).toBeVisible();
    await pause(page, 2_000);
    await page.getByRole("tab", { name: "Summary" }).click();
    await expect(page.getByRole("table", { name: "API endpoints" })).toBeVisible();
  });

  await record(browser, url, "06-agents-and-skills", fx.admin, async (page) => {
    await page.goto(`${ws}/agents`);
    await expect(page.getByRole("button", { name: "Run Supervisor" })).toBeVisible();
    await pause(page, 1_500);
    await page.getByRole("button", { name: "Run Supervisor" }).click();
    await page
      .getByRole("dialog", { name: "Run Supervisor" })
      .getByLabel("Task")
      .pressSequentially("Summarize the refund policy for a new support agent.", { delay: 30 });
    await pause(page);
    await page.keyboard.press("Escape");
    await page.goto(`${ws}/skills`);
    await page.waitForLoadState("networkidle");
    await pause(page, 1_500);
    await page.goto(`${ws}/integrations`);
    await page.waitForLoadState("networkidle");
  });

  await record(browser, url, "07-language-and-theme", fx.admin, async (page) => {
    const language = page.getByRole("radiogroup", { name: "Language" });
    await language.getByRole("radio", { name: "TR" }).click();
    await pause(page, 1_800);
    await page.getByRole("navigation").first().getByRole("link").nth(2).click();
    await page.waitForLoadState("networkidle");
    await pause(page, 1_200);
    await page.getByRole("radiogroup").first().getByRole("radio", { name: "EN" }).click();
    await pause(page);
    await page.getByRole("button", { name: "Switch to light mode" }).click();
    await pause(page, 1_800);
    await page.getByRole("button", { name: "Switch to dark mode" }).click();
  });
});
