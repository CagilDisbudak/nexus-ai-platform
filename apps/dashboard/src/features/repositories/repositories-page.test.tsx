import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { RepositoriesPage } from "@/features/repositories/repositories-page";
import type { Repository, RepositoryVersion } from "@/lib/api/repositories";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch, problemResponse } from "@/test/utils";

const LIST_URL = `/api/v1/knowledge/repositories?workspace_id=${WORKSPACE_ID}`;

function version(overrides: Partial<RepositoryVersion> = {}): RepositoryVersion {
  return {
    id: "0193b7c2-0000-7000-8000-0000000000c1",
    repository_id: "0193b7c2-0000-7000-8000-0000000000c0",
    number: 1,
    status: "processing",
    stage: "parse",
    progress: 30,
    attempts: 1,
    error_code: null,
    error_message: null,
    commit_sha: null,
    content_hash: null,
    snapshot_bytes: null,
    deduplicated_from_id: null,
    stats: {},
    embedding_model: null,
    created_at: "2026-12-06T10:00:00Z",
    completed_at: null,
    ...overrides,
  };
}

const READY = version({
  status: "ready",
  stage: "ready",
  progress: 100,
  stats: {
    files: 42,
    languages: { python: 38, javascript: 1 },
    symbols: { class: 10, function: 30 },
    edges: { IMPORTS: 50, CALLS: 20 },
  },
  completed_at: "2026-12-06T10:00:09Z",
});

function repository(
  name: string,
  latest: RepositoryVersion,
  overrides: Partial<Repository> = {},
): Repository {
  return {
    id: latest.repository_id,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    name,
    source: { type: "sample", url: null, ref: null, sample: "banking-api", filename: null },
    latest_version: latest,
    current_version: latest.status === "ready" ? latest : null,
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
    ...overrides,
  };
}

function renderPage(permissions: string[], list: () => Response) {
  const calls: string[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: permissions });
    if (url === LIST_URL) return list();
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<RepositoriesPage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/repositories",
    initialPath: "/o/acme/w/default/repositories",
    permissions: [],
  });
  return calls;
}

describe("RepositoriesPage", () => {
  it("polls an indexing repository until it is ready, then shows its analysis", async () => {
    let polls = 0;
    const calls = renderPage(["repository:read", "repository:manage"], () => {
      polls += 1;
      return jsonResponse([repository("banking-api", polls < 2 ? version() : READY)]);
    });
    expect(
      await screen.findByRole("heading", { level: 1, name: "Repositories" }),
    ).toBeInTheDocument();
    const progress = await screen.findByRole("progressbar", { name: /Parsing files/ });
    expect(progress).toHaveAttribute("aria-valuenow", "30");
    expect(screen.getByText("Parsing files · 30%")).toBeInTheDocument();
    expect(screen.getByTestId("repository-status")).toHaveTextContent("Indexing");
    expect(screen.getByRole("button", { name: "Sync banking-api" })).toBeDisabled();

    await waitFor(
      () => expect(screen.getByTestId("repository-status")).toHaveTextContent("Ready"),
      {
        timeout: 5000,
      },
    );
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    const row = screen.getByTestId("repository-row");
    expect(within(row).getByTestId("repository-counts")).toHaveTextContent(
      "42 files · 40 symbols · 70 edges",
    );
    expect(within(row).getByText("python")).toBeInTheDocument();
    expect(within(row).getByText("Banking API (sample)")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "banking-api" })).toHaveAttribute(
      "href",
      "/o/acme/w/default/repositories/0193b7c2-0000-7000-8000-0000000000c0",
    );
    expect(screen.getByRole("button", { name: "Sync banking-api" })).toBeEnabled();
    // Polling stops once nothing is indexing.
    const settled = calls.filter((call) => call === `GET ${LIST_URL}`).length;
    await new Promise((resolve) => setTimeout(resolve, 2500));
    expect(calls.filter((call) => call === `GET ${LIST_URL}`)).toHaveLength(settled);
  }, 10_000);

  it("shows a failed version with its error code and message", async () => {
    renderPage(["repository:read"], () =>
      jsonResponse([
        repository(
          "payments",
          version({
            status: "failed",
            stage: "failed",
            error_code: "git_clone_failed",
            error_message: "The repository could not be cloned: not found",
          }),
          {
            source: {
              type: "git",
              url: "https://example.com/org/payments.git",
              ref: null,
              sample: null,
              filename: null,
            },
          },
        ),
      ]),
    );
    expect(await screen.findByTestId("repository-error")).toHaveTextContent("git_clone_failed");
    expect(screen.getByTestId("repository-error")).toHaveTextContent(
      "The repository could not be cloned: not found",
    );
    expect(screen.getByTestId("repository-status")).toHaveTextContent("Failed");
    // Read-only: no management actions.
    expect(screen.queryByRole("button", { name: /Sync/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect repository" })).not.toBeInTheDocument();
  });

  it("offers to connect a repository when there is none, and shows errors with a retry", async () => {
    let attempts = 0;
    renderPage(["repository:read", "repository:manage"], () => {
      attempts += 1;
      return attempts === 1
        ? problemResponse(503, { code: "unavailable", title: "Service unavailable" })
        : jsonResponse([]);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Service unavailable");
    await userEvent.setup().click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No repositories yet")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Connect repository" }).length).toBeGreaterThan(0);
  });

  it("explains when repositories cannot be viewed", async () => {
    const calls = renderPage(["agent:read"], () => jsonResponse([]));
    expect(
      await screen.findByText("You can't view repositories in this workspace"),
    ).toBeInTheDocument();
    expect(calls).not.toContain(`GET ${LIST_URL}`);
  });
});
