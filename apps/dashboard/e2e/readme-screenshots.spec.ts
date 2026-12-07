import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, request, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * Regenerates the README screenshots from the real application (no mockups):
 *   make up && NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots
 * Data is created through the public API with synthetic people and organizations.
 *
 * The Playground screenshot shows a real local model when LM Studio is configured:
 *   NEXUS_SCREENSHOT_LM_STUDIO_URL=http://host.docker.internal:1234/v1
 *   NEXUS_SCREENSHOT_LM_STUDIO_MODEL=qwen/qwen3.6-35b-a3b
 * Without them it shows the deterministic provider, which is labeled as simulated.
 *
 * NEXUS_SCREENSHOT_ONLY=15-agents,16-skills refreshes only the named screenshots (the flow still runs), so
 * screenshots taken with a real model are not replaced by simulated ones.
 */
test.skip(
  !process.env.NEXUS_CAPTURE_SCREENSHOTS,
  "Set NEXUS_CAPTURE_SCREENSHOTS=1 to capture screenshots.",
);
test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "dark" });
// A real local model and the first knowledge ingestion can take a while on a developer machine.
test.setTimeout(20 * 60_000);

const OUTPUT_DIR = fileURLToPath(new URL("../../../docs/assets/screenshots/", import.meta.url));
const PASSWORD = "Correct-Horse-Battery-Staple-2026";
const LM_STUDIO_URL = process.env.NEXUS_SCREENSHOT_LM_STUDIO_URL ?? "";
const LM_STUDIO_MODEL = process.env.NEXUS_SCREENSHOT_LM_STUDIO_MODEL ?? "";
const ONLY = new Set(
  (process.env.NEXUS_SCREENSHOT_ONLY ?? "")
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean),
);

/** Synthetic policies for the knowledge screenshots: [filename, title, Markdown]. */
const KNOWLEDGE_DOCUMENTS: [string, string, string][] = [
  [
    "refund-policy.md",
    "Customer refund policy",
    `# Customer refund policy

Refunds are issued within 14 days after the returned item arrives at our warehouse.
Store credit is available immediately for returns without a receipt.

## Card limits

Business accounts have a daily card limit of 5,000 EUR. Personal accounts have a daily card limit of 1,500 EUR.
`,
  ],
  [
    "travel-policy.md",
    "Travel and expenses",
    `# Travel and expenses

Economy class is booked for flights under six hours; business class needs a director's approval.

## Hotels

Hotel stays are reimbursed up to 180 EUR per night, or 220 EUR in Paris and London.
`,
  ],
];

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

async function capture(page: Page, name: string, { live = false } = {}): Promise<void> {
  if (ONLY.size > 0 && !ONLY.has(name)) {
    return;
  }
  // Pages with a live stream (an execution waiting for approval) never become network-idle.
  await (live ? page.waitForTimeout(1_000) : page.waitForLoadState("networkidle"));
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
  const teammateTokens: Record<string, string> = {};
  for (const person of people) {
    const email = `${person.key}.${stamp}@example.com`;
    teammateTokens[person.key] = await register(teammates, email, person.name);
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

  // Phase 2: model providers, budgets, usage, and the Playground.
  const orgApi = `/api/v1/organizations/${org.id}`;
  const simulated = await post<{ id: string }>(page.request, token, `${orgApi}/model-providers`, {
    name: "Simulated",
    kind: "deterministic",
  });
  await post(page.request, token, `${orgApi}/models`, {
    provider_id: simulated.id,
    alias: "echo-1",
    provider_model: "echo-1",
    priority: 200,
  });
  let playgroundModel = "echo-1";
  if (LM_STUDIO_URL && LM_STUDIO_MODEL) {
    const lmStudio = await post<{ id: string }>(page.request, token, `${orgApi}/model-providers`, {
      name: "LM Studio",
      kind: "lm_studio",
      base_url: LM_STUDIO_URL,
    });
    playgroundModel = "qwen-local";
    await post(page.request, token, `${orgApi}/models`, {
      provider_id: lmStudio.id,
      alias: playgroundModel,
      provider_model: LM_STUDIO_MODEL,
      supports_tools: true,
      context_window: 8192,
      input_cost_per_million: "0.20",
      output_cost_per_million: "0.60",
      priority: 100,
      default_reasoning_effort: "none",
    });
  }
  await post(page.request, token, `${orgApi}/budgets`, {
    scope: "organization",
    period: "monthly",
    limit_usd: "25",
  });
  for (const topic of ["refund policy", "card limits", "chargebacks", "settlement times"]) {
    await post(page.request, token, "/api/v1/llm/chat/completions", {
      workspace_id: payments.id,
      model: "echo-1",
      messages: [{ role: "user", content: `Summarize our ${topic}.` }],
      max_tokens: 128,
    });
  }

  await page.goto(`/o/${org.slug}/model-providers`);
  await expect(page.getByRole("heading", { level: 1, name: "Model providers" })).toBeVisible();
  await capture(page, "09-model-providers");

  await page.goto(`/o/${org.slug}/w/default/playground`);
  await page.getByRole("combobox", { name: "Model" }).click();
  await page.getByRole("option", { name: new RegExp(`^${playgroundModel}`) }).click();
  await page.getByRole("combobox", { name: "Reasoning" }).click();
  await page.getByRole("option", { name: "Off", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Message" })
    .fill("In two sentences, why does tenant isolation matter for an enterprise AI platform?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 5 * 60_000 });
  await expect(page.getByText("Time to first token")).toBeVisible();
  await capture(page, "10-playground");

  await page.goto(`/o/${org.slug}/llm-usage`);
  await expect(page.getByRole("heading", { level: 1, name: "LLM usage" })).toBeVisible();
  await capture(page, "11-llm-usage");

  // Phase 3: a knowledge base with ready documents and an answer with citations.
  const headers = { Authorization: `Bearer ${token}` };
  const workspaceList = (await (await page.request.get(workspaces, { headers })).json()) as {
    id: string;
    is_default: boolean;
  }[];
  const defaultWorkspace = workspaceList.find((item) => item.is_default);
  expect(defaultWorkspace).toBeDefined();
  const knowledgeBase = await post<{ id: string }>(page.request, token, "/api/v1/knowledge/bases", {
    workspace_id: defaultWorkspace?.id,
    name: "Customer policies",
    description: "Refunds, card limits, and travel rules for support agents.",
    chunking_strategy: "markdown",
  });
  for (const [filename, title, content] of KNOWLEDGE_DOCUMENTS) {
    const uploaded = await page.request.post(
      `/api/v1/knowledge/bases/${knowledgeBase.id}/documents`,
      {
        headers,
        multipart: {
          file: { name: filename, mimeType: "text/markdown", buffer: Buffer.from(content) },
          title,
        },
      },
    );
    expect(uploaded.status(), await uploaded.text()).toBe(201);
  }
  await expect
    .poll(
      async () =>
        (
          (await (
            await page.request.get(`/api/v1/knowledge/bases/${knowledgeBase.id}`, { headers })
          ).json()) as { ready_document_count: number }
        ).ready_document_count,
      { timeout: 180_000 },
    )
    .toBe(KNOWLEDGE_DOCUMENTS.length);
  await page.goto(`/o/${org.slug}/w/default/knowledge/${knowledgeBase.id}`);
  await expect(page.getByRole("heading", { level: 1, name: "Customer policies" })).toBeVisible();
  await expect(page.getByText("Ready").first()).toBeVisible();
  await capture(page, "12-knowledge-base");

  await page.goto(`/o/${org.slug}/w/default/knowledge?tab=ask`);
  if (LM_STUDIO_URL && LM_STUDIO_MODEL) {
    await page.getByRole("combobox", { name: "Model" }).click();
    await page.getByRole("option", { name: /^qwen-local/ }).click();
  } else {
    await page.getByRole("button", { name: "Extractive" }).click();
  }
  await page
    .getByLabel("Question")
    .fill("How long does a refund take, and what is the daily limit on a business card?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("article", { name: "Knowledge answer" })).toBeVisible({
    timeout: 5 * 60_000,
  });
  await capture(page, "13-knowledge-answer");

  // Phase 4: default agents, a skill, approved memory, and (with a real model) a multi-agent execution
  // followed live in the dashboard.
  const agentsApi = `/api/v1/agents`;
  const workspaceQuery = `workspace_id=${defaultWorkspace?.id}`;
  await post(page.request, token, `${agentsApi}/defaults?${workspaceQuery}`, {});
  await post(
    page.request,
    token,
    `${agentsApi}/skills/catalog/incident-analysis/install?${workspaceQuery}`,
    {},
  );
  await post(
    page.request,
    token,
    `${agentsApi}/skills/catalog/rest-api-design/install?${workspaceQuery}`,
    {},
  );
  for (const [content, kind] of [
    ["Support answers about refunds must name the policy document and its version.", "preference"],
    ["Business card limit questions usually come from finance team leads.", "insight"],
  ]) {
    await post(page.request, token, `${agentsApi}/memory`, {
      workspace_id: defaultWorkspace?.id,
      content,
      kind,
    });
  }
  await page.goto(`/o/${org.slug}/w/default/agents`);
  await expect(page.getByRole("button", { name: "Run Supervisor" })).toBeVisible();
  await capture(page, "15-agents");

  if (LM_STUDIO_URL && LM_STUDIO_MODEL) {
    await page.getByRole("button", { name: "Run Supervisor" }).click();
    const runDialog = page.getByRole("dialog", { name: "Run Supervisor" });
    await runDialog
      .getByLabel("Task")
      .fill(
        "How long does a refund take after the item arrives, and what happens without a receipt? " +
          "Ask the research agent, then save a short report.",
      );
    await runDialog.getByRole("button", { name: "Run agent" }).click();
    await expect(page).toHaveURL(/\/w\/default\/executions\/[0-9a-f-]{36}$/);
    const timeline = page.getByRole("region", { name: "Execution timeline" });
    await expect(timeline.getByText("Timeline ended · Completed")).toBeVisible({
      timeout: 8 * 60_000,
    });
    await capture(page, "14-agent-execution");
  }

  await page.goto(`/o/${org.slug}/w/default/skills`);
  await expect(page.getByRole("link", { name: "incident-analysis" })).toBeVisible();
  await capture(page, "16-skills");

  await page.goto(`/o/${org.slug}/w/default/memory`);
  await expect(page.getByText(/finance team leads/)).toBeVisible();
  await capture(page, "17-memory");

  // Phase 5: an MCP server with reviewed tools, an approval of an exact action, and (with a real model) an agent
  // that waits for it. Priya Raman (security reviewer) approves; the requester cannot (separation of duties).
  const hub = "/api/v1/integrations";
  const server = await post<{ id: string }>(page.request, token, `${hub}/servers`, {
    workspace_id: defaultWorkspace?.id,
    key: "desk",
    name: "Service desk (demo)",
    description: "Credential-free demonstration MCP server.",
    transport: "streamable_http",
    url: "http://mcp-demo-server:8000/mcp",
  });
  const discovered = (await (
    await page.request.get(
      `${hub}/tools?workspace_id=${defaultWorkspace?.id}&server_id=${server.id}`,
      {
        headers,
      },
    )
  ).json()) as { id: string; name: string }[];
  for (const tool of discovered.filter((t) =>
    ["search_tickets", "get_ticket", "notify_customer"].includes(t.name),
  )) {
    const reviewed = await page.request.patch(`${hub}/tools/${tool.id}`, {
      headers,
      data: { enabled: true },
    });
    expect(reviewed.ok(), await reviewed.text()).toBeTruthy();
  }
  await page.goto(`/o/${org.slug}/w/default/integrations/${server.id}`);
  await expect(page.getByRole("heading", { level: 1, name: /Service desk/ })).toBeVisible();
  await capture(page, "18-mcp-server");

  let approvalId: string;
  let executionId = "";
  if (LM_STUDIO_URL && LM_STUDIO_MODEL) {
    await post(page.request, token, `/api/v1/agents`, {
      workspace_id: defaultWorkspace?.id,
      key: "support",
      name: "Support",
      description: "Answers service desk tickets and keeps customers informed.",
      config: {
        system_prompt:
          "You are the service desk agent. Look tickets up with the tools and notify customers when asked. " +
          "Keep messages short and factual.",
        model: "qwen-local",
        mcp_tools: ["desk/search_tickets", "desk/get_ticket", "desk/notify_customer"],
        max_iterations: 6,
      },
    });
    await page.goto(`/o/${org.slug}/w/default/agents`);
    await page.getByRole("button", { name: "Run Support" }).click();
    const runDialog = page.getByRole("dialog", { name: "Run Support" });
    await runDialog
      .getByLabel("Task")
      .fill(
        "Find the ticket about the refund that was not received and notify that customer that the refund " +
          "was issued today.",
      );
    await runDialog.getByRole("button", { name: "Run agent" }).click();
    await expect(page).toHaveURL(/\/w\/default\/executions\/[0-9a-f-]{36}$/);
    executionId = page.url().split("/").pop() ?? "";
    await expect(page.getByText("Waiting for approval").first()).toBeVisible({
      timeout: 6 * 60_000,
    });
    await capture(page, "20-agent-waiting-for-approval", { live: true });
    const execution = (await (
      await page.request.get(`/api/v1/agents/executions/${executionId}`, { headers })
    ).json()) as { tool_invocations: { status: string; approval_id: string | null }[] };
    approvalId =
      execution.tool_invocations.find((call) => call.status === "waiting_approval")?.approval_id ??
      "";
  } else {
    const blocked = await page.request.post(`${hub}/tools/invoke`, {
      headers,
      data: {
        workspace_id: defaultWorkspace?.id,
        tool: "desk/notify_customer",
        arguments: { ticket_id: "SD-1001", message: "Your refund was issued today." },
        context: { evidence: "The customer asked for a status update twice." },
      },
    });
    expect(blocked.status()).toBe(409);
    approvalId = ((await blocked.json()) as { approval: { id: string } }).approval.id;
  }
  expect(approvalId).not.toBe("");
  await page.goto(`/o/${org.slug}/approvals/${approvalId}`);
  await expect(page.getByText("You requested this action")).toBeVisible();
  await capture(page, "19-approval");
  if (executionId) {
    // The security reviewer approves; the agent resumes from its checkpoint and sends the message once.
    const approved = await page.request.post(
      `/api/v1/organizations/${org.id}/approvals/${approvalId}/approve`,
      {
        headers: { Authorization: `Bearer ${teammateTokens["priya.raman"]}` },
        data: { comment: "Refund confirmed in the ledger." },
      },
    );
    expect(approved.ok(), await approved.text()).toBeTruthy();
    await expect
      .poll(
        async () =>
          (
            (await (
              await page.request.get(`/api/v1/agents/executions/${executionId}`, { headers })
            ).json()) as { status: string }
          ).status,
        { timeout: 6 * 60_000, intervals: [2_000] },
      )
      .toBe("COMPLETED");
  }

  // Phase 6: the sample repository analyzed with Tree-sitter: files, the code graph, and the summary.
  const repository = await post<{ repository: { id: string } }>(
    page.request,
    token,
    "/api/v1/knowledge/repositories",
    {
      workspace_id: defaultWorkspace?.id,
      name: "banking-api",
      source: { type: "sample", name: "banking-api" },
    },
  );
  const repositoryId = repository.repository.id;
  await expect
    .poll(
      async () =>
        (
          (await (
            await page.request.get(`/api/v1/knowledge/repositories/${repositoryId}`, { headers })
          ).json()) as { latest_version?: { status?: string } }
        ).latest_version?.status,
      { timeout: 180_000 },
    )
    .toBe("ready");
  await page.goto(`/o/${org.slug}/w/default/repositories/${repositoryId}`);
  const files = page.getByRole("navigation", { name: "Repository files" });
  await files.getByRole("button", { name: "services.py", exact: true }).click();
  await expect(page.getByTestId("code-viewer").locator(".view-lines")).toContainText(
    "Business rules",
  );
  await capture(page, "21-repository-files");
  await page.getByRole("tab", { name: "Graph" }).click();
  await expect(page.getByTestId("graph-node").first()).toBeVisible();
  await page.waitForTimeout(1_000);
  await capture(page, "22-code-graph");
  await page.getByRole("tab", { name: "Summary" }).click();
  await expect(page.getByRole("table", { name: "API endpoints" })).toBeVisible();
  await capture(page, "23-repository-summary");

  // Phase 7: the bundled benchmark evaluated with every model-free strategy, and the RAG Playground.
  const sample = await post<{ knowledge_base_id: string; dataset: { id: string } }>(
    page.request,
    token,
    "/api/v1/knowledge/evaluations/samples/banking-policies",
    { workspace_id: defaultWorkspace?.id },
  );
  await expect
    .poll(
      async () =>
        (
          (await (
            await page.request.get(
              `/api/v1/knowledge/bases/${sample.knowledge_base_id}/documents?status=ready&limit=200`,
              { headers },
            )
          ).json()) as { count: number }
        ).count,
      { timeout: 300_000 },
    )
    .toBe(10);
  const catalog = (await (
    await page.request.get(`/api/v1/knowledge/strategies?workspace_id=${defaultWorkspace?.id}`, {
      headers,
    })
  ).json()) as { key: string; label: string; available: boolean; uses_model: boolean }[];
  const modelFree = catalog.filter((item) => item.available && !item.uses_model);
  const evaluation = await post<{ id: string }>(
    page.request,
    token,
    "/api/v1/knowledge/evaluations/runs",
    {
      workspace_id: defaultWorkspace?.id,
      dataset_id: sample.dataset.id,
      knowledge_base_ids: [sample.knowledge_base_id],
      strategies: modelFree.map((item) => item.key),
      name: "Banking policies · model-free strategies",
    },
  );
  await expect
    .poll(
      async () =>
        (
          (await (
            await page.request.get(`/api/v1/knowledge/evaluations/runs/${evaluation.id}`, {
              headers,
            })
          ).json()) as { status: string }
        ).status,
      { timeout: 300_000 },
    )
    .toBe("completed");
  await page.goto(`/o/${org.slug}/w/default/evaluations/runs/${evaluation.id}`);
  await expect(page.getByRole("table", { name: "Strategy summary" })).toBeVisible();
  await capture(page, "25-evaluation-run");

  await page.goto(`/o/${org.slug}/w/default/knowledge?tab=compare`);
  await page.getByLabel("Question").fill("Which board approves a change to a daily limit cap?");
  for (const item of modelFree.filter((entry) => !["classic", "rerank"].includes(entry.key)))
    await page.getByLabel(item.label, { exact: true }).click();
  await page.getByRole("button", { name: /Compare \d+ strategies/ }).click();
  await expect(page.getByTestId("strategy-classic")).toContainText("Passages", { timeout: 60_000 });
  await capture(page, "24-rag-playground");

  // Captured last so the overview shows the gateway's models, requests, and cost.
  await page.goto(`/o/${org.slug}/w/default/overview`);
  await expect(page.getByRole("heading", { level: 1, name: "Default" })).toBeVisible();
  await capture(page, "02-overview");
});

// Workflows need the enterprise profile (make up-enterprise). Run alone with:
//   NEXUS_CAPTURE_SCREENSHOTS=1 pnpm --dir apps/dashboard test:e2e readme-screenshots -g workflow
test("capture workflow screenshots", async ({ page }) => {
  mkdirSync(OUTPUT_DIR, { recursive: true });
  const stamp = Date.now().toString(36);
  const token = await register(page.request, `omar.haddad.${stamp}@example.com`, "Omar Haddad");
  const org = await post<{ id: string; slug: string }>(
    page.request,
    token,
    "/api/v1/organizations",
    {
      name: "Northwind Finance",
    },
  );
  const workspaces = (await (
    await page.request.get(`/api/v1/organizations/${org.id}/workspaces`, {
      headers: { Authorization: `Bearer ${token}` },
    })
  ).json()) as { results?: { id: string }[] } | { id: string }[];
  const workspaceId = (Array.isArray(workspaces) ? workspaces : (workspaces.results ?? []))[0]?.id;
  const node = (id: string, type: string, label: string, x: number, y: number, config = {}) => ({
    id,
    type,
    label,
    config,
    position: { x, y },
  });
  const edge = (source: string, target: string, kind = "next") => ({
    id: `${source}__${target}`,
    source,
    target,
    kind,
  });
  const workflow = await post<{ id: string; revision: number }>(
    page.request,
    token,
    `/api/v1/workspaces/${workspaceId}/workflows`,
    {
      name: "Payment exception review",
      description: "Large payment exceptions need a reviewer before the customer is notified.",
      graph: {
        inputs: [{ name: "amount" }, { name: "customer" }],
        outputs: [],
        nodes: [
          node("start", "start", "Exception raised", 0, 0),
          node("classify", "transform", "Classify", 200, 0, {
            assignments: { large: "amount > 1000", summary: "customer + ': ' + str(amount)" },
          }),
          node("route", "condition", "Large amount?", 400, 0, { expression: "large" }),
          node("review", "human_approval", "Finance review", 620, -120, {
            title: "Payment exception {{summary}}",
            risk: "internal_write",
          }),
          node("notify", "notification", "Notify operations", 860, 0, {
            message: "Exception {{summary}} processed.",
          }),
          node("declined", "end", "Declined", 860, -240),
          node("done", "end", "Done", 1060, 0),
        ],
        edges: [
          edge("start", "classify"),
          edge("classify", "route"),
          edge("route", "review", "true"),
          edge("route", "notify", "false"),
          edge("review", "notify", "approved"),
          edge("review", "declined", "rejected"),
          edge("notify", "done"),
        ],
      },
    },
  );
  await post(
    page.request,
    token,
    `/api/v1/workspaces/${workspaceId}/workflows/${workflow.id}/publish`,
    { revision: workflow.revision },
  );
  const run = await post<{ id: string }>(
    page.request,
    token,
    `/api/v1/workspaces/${workspaceId}/workflows/${workflow.id}/runs`,
    { inputs: { amount: 2500, customer: "Contoso" }, idempotency_key: `shot-${stamp}` },
  );

  await page.goto(`/o/${org.slug}/w/default/workflows/${workflow.id}`);
  await expect(
    page.getByRole("heading", { level: 1, name: "Payment exception review" }),
  ).toBeVisible();
  await page.locator('.react-flow__node[data-id="review"]').click();
  await expect(page.getByLabel("Title")).toHaveValue("Payment exception {{summary}}");
  await capture(page, "26-workflow-editor");

  await page.goto(`/o/${org.slug}/w/default/workflow-runs/${run.id}`);
  // Captured while the run waits for the finance review (earlier steps completed).
  await expect(
    page.locator('.react-flow__node[data-id="review"] [data-state="active"]'),
  ).toBeVisible({ timeout: 60_000 });
  await capture(page, "27-workflow-run", { live: true });
});
