import { mkdirSync, renameSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  type APIRequestContext,
  type Browser,
  expect,
  type Locator,
  type Page,
  request,
  test,
} from "@playwright/test";

/**
 * Records the README animations from the real application (no mockups):
 *   make up && NEXUS_CAPTURE_GIFS=1 \
 *     NEXUS_GIF_LM_STUDIO_URL=http://host.docker.internal:1234/v1 \
 *     NEXUS_GIF_LM_STUDIO_MODEL=qwen/qwen3.6-35b-a3b \
 *     pnpm --dir apps/dashboard test:e2e readme-gifs
 *   scripts/make-readme-gifs.sh
 *
 * Each flow is one short story recorded in its own browser context. A visible cursor, click ripples, and numbered
 * captions are drawn on top of the page so the GIF explains itself. Sign-in happens before the recording's start
 * offset (`<name>.start`), which the conversion script trims. Answers come from the local model; without one, the
 * flows that need a model are skipped. Data is created through the public API with synthetic people and companies.
 */
test.skip(!process.env.NEXUS_CAPTURE_GIFS, "Set NEXUS_CAPTURE_GIFS=1 to record the README GIFs.");
test.setTimeout(20 * 60_000);

const VIDEO_DIR = fileURLToPath(new URL("../../../docs/assets/gifs/raw/", import.meta.url));
const SIZE = { width: 1200, height: 750 };
const PASSWORD = "Correct-Horse-Battery-Staple-2026";
const LM_STUDIO_URL = process.env.NEXUS_GIF_LM_STUDIO_URL ?? "";
const LM_STUDIO_MODEL = process.env.NEXUS_GIF_LM_STUDIO_MODEL ?? "";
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

const OVERLAY = fileURLToPath(new URL("./support/demo-overlay.js", import.meta.url));

/** Shows a numbered caption (drawn by `support/demo-overlay.js`) and holds it long enough to read. */
async function caption(page: Page, step: number, text: string, hold = 1_400): Promise<void> {
  const html = `<b>${step}</b><span>${text}</span>`;
  await page.evaluate(`window.__demoCaption(${JSON.stringify(html)})`);
  await page.waitForTimeout(hold);
}

/** Glides the visible cursor to the middle of an element. */
async function point(page: Page, target: Locator, hold = 500): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (!box) throw new Error("The element has no bounding box.");
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 28 });
  await page.waitForTimeout(hold);
}

async function click(page: Page, target: Locator): Promise<void> {
  await point(page, target, 300);
  await target.click();
}

async function type(page: Page, target: Locator, text: string): Promise<void> {
  await click(page, target);
  await target.pressSequentially(text, { delay: 38 });
}

/** The recording in progress: when its video started and the waits to cut from the GIF. */
const recording = { started: 0, cuts: [] as [number, number][] };
const elapsed = () => (Date.now() - recording.started) / 1000;

/**
 * Waits for slow work (a model answering) and marks the wait for removal from the GIF, keeping its first second so
 * the loading state stays visible. The README says that waits are shortened.
 */
async function fastForward(page: Page, until: () => Promise<void>): Promise<void> {
  await page.waitForTimeout(1_000);
  const from = elapsed();
  await until();
  const to = elapsed() - 0.2;
  if (to - from > 0.5) recording.cuts.push([from, to]);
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

interface Fixture {
  orgSlug: string;
  admin: string;
  reviewer: string;
  repositoryId: string;
  hasModel: boolean;
}

/** Creates the organization, a local model, a knowledge base, a pending approval, and an analyzed repository. */
async function prepare(baseURL: string): Promise<Fixture> {
  const api = await request.newContext({ baseURL });
  const stamp = Date.now().toString(36);
  const admin = `maya.chen.${stamp}@example.com`;
  const reviewer = `priya.raman.${stamp}@example.com`;
  const token = await register(api, admin, "Maya Chen");
  await register(api, reviewer, "Priya Raman");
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

  const hasModel = Boolean(LM_STUDIO_URL && LM_STUDIO_MODEL);
  if (hasModel) {
    const provider = await call<{ id: string }>(api, token, "post", `${orgApi}/model-providers`, {
      name: "LM Studio",
      kind: "lm_studio",
      base_url: LM_STUDIO_URL,
    });
    await call(api, token, "post", `${orgApi}/models`, {
      provider_id: provider.id,
      alias: "qwen-local",
      provider_model: LM_STUDIO_MODEL,
      supports_tools: true,
      context_window: 8192,
      input_cost_per_million: "0.20",
      output_cost_per_million: "0.60",
      priority: 100,
      default_reasoning_effort: "none",
    });
    // Warm the model so the recordings do not show its first-load delay.
    await call(api, token, "post", "/api/v1/llm/chat/completions", {
      workspace_id: workspaceId,
      model: "qwen-local",
      messages: [{ role: "user", content: "Reply with OK." }],
      max_tokens: 8,
    });
  }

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

  // An external write requested through the MCP hub waits for a person other than the requester.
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
  await api.dispose();
  return { orgSlug: org.slug, admin, reviewer, repositoryId, hasModel };
}

/**
 * Records one story as `<name>.webm`. The person signs in through the API (refresh cookie), the start page loads,
 * and `<name>.start` records the second at which the story begins, so the GIF skips sign-in and page loading.
 */
async function record(
  browser: Browser,
  baseURL: string,
  name: string,
  email: string,
  startPath: string,
  story: (page: Page) => Promise<void>,
): Promise<void> {
  if (ONLY.size > 0 && !ONLY.has(name)) return;
  const context = await browser.newContext({
    baseURL,
    viewport: SIZE,
    colorScheme: "dark",
    recordVideo: { dir: VIDEO_DIR, size: SIZE },
  });
  await context.addInitScript({ path: OVERLAY });
  const page = await context.newPage();
  recording.started = Date.now();
  recording.cuts = [];
  // Sign-in is rate limited; wait out a burst instead of failing the recording.
  await expect
    .poll(
      async () =>
        (
          await page.request.post("/api/v1/auth/login", {
            data: { email, password: PASSWORD },
          })
        ).status(),
      { timeout: 60_000, intervals: [2_000] },
    )
    .toBe(200);
  await page.goto(startPath);
  await expect(page.getByRole("navigation", { name: "Areas" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.mouse.move(SIZE.width / 2, SIZE.height / 2);
  await page.waitForTimeout(400);
  writeFileSync(`${VIDEO_DIR}${name}.start`, `${elapsed()}\n`);
  await story(page);
  await page.waitForTimeout(2_500);
  writeFileSync(
    `${VIDEO_DIR}${name}.cuts`,
    recording.cuts.map(([from, to]) => `${from.toFixed(2)} ${to.toFixed(2)}\n`).join(""),
  );
  const video = page.video();
  await context.close();
  if (video) renameSync(await video.path(), `${VIDEO_DIR}${name}.webm`);
}

test("record README GIFs", async ({ browser, baseURL }) => {
  mkdirSync(VIDEO_DIR, { recursive: true });
  const url = baseURL ?? "http://localhost:8300";
  const fx = await prepare(url);
  const ws = `/o/${fx.orgSlug}/w/default`;

  if (fx.hasModel)
    await record(
      browser,
      url,
      "01-ask-your-documents",
      fx.admin,
      `${ws}/knowledge?tab=ask`,
      async (page) => {
        await caption(page, 1, "Ask a question about your own documents");
        await type(
          page,
          page.getByLabel("Question"),
          "How long does a refund take, and what is the daily limit on a business card?",
        );
        await caption(page, 2, "A local model answers using only the retrieved passages", 600);
        await click(page, page.getByRole("button", { name: "Ask", exact: true }));
        const answer = page.getByRole("article", { name: "Knowledge answer" });
        await fastForward(page, () => expect(answer).toBeVisible({ timeout: 120_000 }));
        await point(page, answer.getByTestId("knowledge-answer"), 1_800);
        await caption(page, 3, "Every statement links to the passage it comes from", 600);
        await click(page, answer.getByRole("button", { name: "Source 1" }).first());
        await page.waitForTimeout(2_200);
      },
    );

  await record(
    browser,
    url,
    "02-human-approval",
    fx.reviewer,
    `/o/${fx.orgSlug}/approvals`,
    async (page) => {
      await caption(page, 1, "A tool call that writes outside the platform waits for a person");
      await click(page, page.getByRole("link", { name: "desk/notify_customer" }).first());
      await page.waitForLoadState("networkidle");
      await caption(page, 2, "The reviewer sees the exact tool, arguments, and action hash", 400);
      await point(page, page.getByText("Arguments", { exact: true }), 1_600);
      await point(page, page.getByText("Action hash (SHA-256)"), 1_400);
      await caption(page, 3, "Approve it; the requester could not approve their own request", 600);
      await click(page, page.getByRole("button", { name: "Approve" }));
      const dialog = page.getByRole("dialog", { name: "Approve this exact action?" });
      await type(page, dialog.getByLabel("Comment (optional)"), "Refund confirmed in the ledger.");
      await click(page, dialog.getByRole("button", { name: "Approve" }));
      await expect(page.getByTestId("approval-status")).toHaveText("Approved");
      await caption(page, 4, "The decision is recorded in an append-only history", 400);
      await point(page, page.getByText("Decision history"), 2_000);
    },
  );

  if (fx.hasModel)
    await record(browser, url, "03-model-playground", fx.admin, `${ws}/overview`, async (page) => {
      await caption(page, 1, "Press ⌘K to jump anywhere");
      await page.keyboard.press("ControlOrMeta+k");
      await page.waitForTimeout(500);
      await page
        .getByPlaceholder("Search pages, workspaces, and preferences…")
        .pressSequentially("playground", { delay: 80 });
      await page.waitForTimeout(700);
      await page.keyboard.press("Enter");
      await expect(page.getByRole("heading", { level: 1, name: "Playground" })).toBeVisible();
      await caption(
        page,
        2,
        "Chat with any model through the gateway: here, Qwen 3.6 in LM Studio",
        400,
      );
      await type(
        page,
        page.getByRole("textbox", { name: "Message" }),
        "In two sentences, why does tenant isolation matter?",
      );
      await click(page, page.getByRole("button", { name: "Send" }));
      await fastForward(page, () =>
        expect(page.getByText("Time to first token")).toBeVisible({ timeout: 120_000 }),
      );
      await caption(page, 3, "Tokens, cost, and latency are recorded for every call", 400);
      await point(page, page.getByText("Time to first token"), 2_200);
    });

  await record(
    browser,
    url,
    "04-code-intelligence",
    fx.admin,
    `${ws}/repositories/${fx.repositoryId}`,
    async (page) => {
      await caption(page, 1, "A connected repository, analyzed with Tree-sitter");
      const files = page.getByRole("navigation", { name: "Repository files" });
      await click(page, files.getByRole("button", { name: "services.py", exact: true }));
      await expect(page.getByTestId("code-viewer").locator(".view-lines")).toContainText(
        "Business rules",
      );
      await page.waitForTimeout(1_200);
      await caption(page, 2, "Files, classes, and calls become an interactive code graph", 400);
      await click(page, page.getByRole("tab", { name: "Graph" }));
      const nodes = page.getByTestId("graph-node");
      await expect(nodes.first()).toBeVisible();
      await page.waitForTimeout(600);
      await nodes.last().scrollIntoViewIfNeeded();
      await page.waitForTimeout(800);
      await click(page, nodes.nth(3));
      await page.waitForTimeout(1_800);
      await caption(page, 3, "The summary lists endpoints, models, tests, and dependencies", 400);
      await click(page, page.getByRole("tab", { name: "Summary" }));
      await expect(page.getByRole("table", { name: "API endpoints" })).toBeVisible();
      await page.waitForTimeout(800);
      await point(page, page.getByRole("table", { name: "API endpoints" }), 2_000);
    },
  );
});
