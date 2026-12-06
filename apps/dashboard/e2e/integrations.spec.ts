import { expect, request, test } from "@playwright/test";

// Registration is rate limited per client IP; this run registers two accounts (requester and approver).
const PASSWORD = "Correct-Horse-Battery-Staple-2026";
// The demonstration MCP server as the hub reaches it inside Compose.
const DEMO_SERVER_URL = "http://mcp-demo-server:8000/mcp";
const NOTIFY_ARGUMENTS = '{"ticket_id": "SD-1001", "message": "Refund issued"}';

test.setTimeout(3 * 60_000);

test("register an MCP server, review tools, and complete an approval with separation of duties", async ({
  page,
  browser,
  baseURL,
}) => {
  const stamp = Date.now().toString();
  const slug = `e2e-mcp-${stamp}`;

  // The requester: registers and creates an organization through the browser.
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Tool Requester");
  await page.getByLabel("Work email").fill(`e2e-mcp-${stamp}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByLabel("Organization name").fill(`E2E MCP ${stamp}`);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page).toHaveURL(new RegExp(`/o/${slug}/w/default/overview$`));

  const nav = page.getByRole("navigation", { name: "Main" });

  // Integrations: add the demo server over Streamable HTTP; discovery finds 10 tools, all disabled.
  await nav.getByRole("link", { name: "Integrations" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Integrations" })).toBeVisible();
  await expect(page.getByText("No MCP servers yet")).toBeVisible();
  await page.getByRole("button", { name: "Add server" }).first().click();
  const addDialog = page.getByRole("dialog", { name: "Add MCP server" });
  await addDialog.getByLabel("Name", { exact: true }).fill("Service desk");
  await addDialog.getByLabel("Key", { exact: true }).fill("desk");
  await addDialog.getByLabel("URL", { exact: true }).fill(DEMO_SERVER_URL);
  await addDialog.getByRole("button", { name: "Add server" }).click();
  await expect(addDialog).toBeHidden({ timeout: 30_000 });

  await expect(page.getByRole("heading", { level: 1, name: /Service desk/ })).toBeVisible();
  const counts = page.getByTestId("tool-counts").first();
  await expect(counts).toContainText("10 tools");
  await expect(counts).toContainText("10 pending review");
  await expect(page.getByTestId("tool-row")).toHaveCount(10);
  await expect(page.getByTestId("tool-row").filter({ hasText: "Needs review" })).toHaveCount(10);
  // Untrusted server text is labelled as such.
  await expect(page.getByText("Reported by the server (untrusted)").first()).toBeVisible();

  // Review and enable search_tickets as read-only.
  await page.getByRole("button", { name: "Review search_tickets" }).click();
  const reviewSearch = page.getByRole("dialog", { name: "Review search_tickets" });
  await reviewSearch.getByRole("radio", { name: /Read-only/ }).check();
  await expect(reviewSearch.getByTestId("risk-explanation")).toContainText("tool:execute_read");
  await expect(reviewSearch.getByTestId("risk-explanation")).toContainText("No approval is needed");
  await reviewSearch.getByRole("button", { name: "Save and enable" }).click();
  await expect(reviewSearch).toBeHidden();

  // Review and enable notify_customer as an external write (always needs an approval).
  await page.getByRole("button", { name: "Review notify_customer" }).click();
  const reviewNotify = page.getByRole("dialog", { name: "Review notify_customer" });
  await reviewNotify.getByRole("radio", { name: /External write/ }).check();
  await expect(reviewNotify.getByTestId("risk-explanation")).toContainText(
    "Every call needs an approval",
  );
  await reviewNotify.getByRole("button", { name: "Save and enable" }).click();
  await expect(reviewNotify).toBeHidden();
  await expect(counts).toContainText("2 enabled");
  await expect(counts).toContainText("8 pending review");

  // A read-only call runs immediately.
  await page.getByRole("button", { name: "Try search_tickets" }).click();
  const trySearch = page.getByRole("dialog", { name: "Try search_tickets" });
  await trySearch.getByLabel("Arguments (JSON)").fill('{"query": "refund"}');
  await trySearch.getByRole("button", { name: "Call tool" }).click();
  await expect(trySearch.getByTestId("tool-output")).toContainText("SD-1001");
  await trySearch.getByRole("button", { name: "Close" }).first().click();
  await expect(trySearch).toBeHidden();

  // An external write first creates an approval request bound to these exact arguments.
  await page.getByRole("button", { name: "Try notify_customer" }).click();
  let tryNotify = page.getByRole("dialog", { name: "Try notify_customer" });
  await tryNotify.getByLabel("Arguments (JSON)").fill(NOTIFY_ARGUMENTS);
  await tryNotify.getByLabel("Reason (optional)").fill("The customer asked for confirmation.");
  await tryNotify.getByRole("button", { name: "Call tool" }).click();
  await expect(tryNotify.getByText("Approval requested")).toBeVisible();
  const approvalId = await tryNotify.getByLabel("Approval ID (optional)").inputValue();
  expect(approvalId).toMatch(/^[0-9a-f-]{36}$/);
  await tryNotify.getByRole("link", { name: "Open approval request" }).click();

  // The requester sees the exact action but cannot decide it (separation of duties).
  const approvalPath = `/o/${slug}/approvals/${approvalId}`;
  await expect(page).toHaveURL(new RegExp(`${approvalPath}$`));
  await expect(page.getByRole("heading", { level: 1, name: "desk/notify_customer" })).toBeVisible();
  await expect(page.getByLabel("Arguments")).toContainText('"ticket_id": "SD-1001"');
  await expect(page.getByTestId("action-hash")).toHaveText(/^[0-9a-f]{64}$/);
  await expect(page.getByTestId("sod-hint")).toContainText("You requested this action");
  await expect(page.getByRole("button", { name: "Approve" })).toBeHidden();
  await expect(page.getByRole("button", { name: "Cancel request" })).toBeVisible();

  // Invite a security reviewer; the link is shown once.
  const reviewerEmail = `e2e-mcp-reviewer-${stamp}@example.com`;
  await nav.getByRole("link", { name: "Team members" }).click();
  await page.getByRole("button", { name: "Invite member" }).click();
  const inviteDialog = page.getByRole("dialog", { name: "Invite member" });
  await inviteDialog.getByLabel("Email").fill(reviewerEmail);
  await inviteDialog.getByRole("combobox", { name: "Role 1" }).click();
  await page.getByRole("option", { name: "Security Reviewer" }).click();
  await inviteDialog.getByRole("button", { name: "Create invitation" }).click();
  const link = await page.getByTestId("invitation-link").textContent();
  expect(link).toMatch(/\/invitations\/nxi_[A-Za-z0-9_-]+$/);
  const invitationPath = new URL(link ?? "").pathname;
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("tab", { name: "Invitations" }).click();
  await expect(page.getByRole("row", { name: new RegExp(reviewerEmail) })).toContainText("Pending");

  // The reviewer registers (API), then accepts the invitation and approves in their own browser.
  const api = await request.newContext({ baseURL });
  const registered = await api.post("/api/v1/auth/register", {
    data: { email: reviewerEmail, password: PASSWORD, display_name: "Security Reviewer" },
  });
  expect(registered.status(), await registered.text()).toBe(201);
  await api.dispose();

  const reviewerContext = await browser.newContext({ baseURL });
  const reviewer = await reviewerContext.newPage();
  await reviewer.goto(invitationPath);
  await expect(reviewer.getByTestId("invitation-organization")).toHaveText(`E2E MCP ${stamp}`);
  await reviewer.getByRole("link", { name: "Sign in to accept" }).click();
  await reviewer.getByLabel("Email").fill(reviewerEmail);
  await reviewer.getByLabel("Password").fill(PASSWORD);
  await reviewer.getByRole("button", { name: "Sign in" }).click();
  await reviewer.getByRole("button", { name: "Accept invitation" }).click();
  await expect(reviewer).toHaveURL(new RegExp(`/o/${slug}/`));

  await reviewer.goto(approvalPath);
  await expect(reviewer.getByTestId("approval-status")).toHaveText("Pending");
  await expect(reviewer.getByText("Requester's stated reason")).toBeVisible();
  await reviewer.getByRole("button", { name: "Approve" }).click();
  const approveDialog = reviewer.getByRole("dialog", { name: "Approve this exact action?" });
  await approveDialog.getByLabel("Comment (optional)").fill("Confirmed with the account manager.");
  await approveDialog.getByRole("button", { name: "Approve" }).click();
  await expect(approveDialog).toBeHidden();
  await expect(reviewer.getByTestId("approval-status")).toHaveText("Approved");
  await expect(reviewer.getByRole("list", { name: "Decision history" })).toContainText(
    "Confirmed with the account manager.",
  );
  await reviewerContext.close();

  // Back as the requester: the same call with the approval runs once.
  await nav.getByRole("link", { name: "Integrations" }).click();
  await page.getByRole("link", { name: "Service desk" }).click();
  await page.getByRole("button", { name: "Try notify_customer" }).click();
  tryNotify = page.getByRole("dialog", { name: "Try notify_customer" });
  await tryNotify.getByLabel("Arguments (JSON)").fill(NOTIFY_ARGUMENTS);
  await tryNotify.getByLabel("Approval ID (optional)").fill(approvalId);
  await tryNotify.getByRole("button", { name: "Call tool" }).click();
  const result = tryNotify.getByRole("region", { name: "Tool result" });
  await expect(result).toContainText("Completed");
  await expect(result).toContainText(`Used approval ${approvalId}`);
  await expect(tryNotify.getByTestId("tool-output")).toContainText("SD-1001");

  // Each approval allows exactly one call.
  await tryNotify.getByRole("button", { name: "Call tool" }).click();
  await expect(tryNotify.getByText("approval_already_used")).toBeVisible();
  await tryNotify.getByRole("button", { name: "Close" }).first().click();

  // Both calls and the refusal are in the invocation history.
  await nav.getByRole("link", { name: "Integrations" }).click();
  await page.getByRole("tab", { name: "Invocation history" }).click();
  const history = page.getByRole("table", { name: "Invocation history" });
  await expect(history.getByRole("row").filter({ hasText: "approval_already_used" })).toHaveCount(
    1,
  );
  await expect(
    history
      .getByRole("row")
      .filter({ hasText: "desk/notify_customer" })
      .filter({ hasText: "completed" }),
  ).toHaveCount(1);
});
