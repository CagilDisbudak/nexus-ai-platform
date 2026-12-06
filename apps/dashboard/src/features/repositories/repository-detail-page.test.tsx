import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { RepositoryDetailPage } from "@/features/repositories/repository-detail-page";
import type { CodeGraph, GraphNode, Repository, RepositoryVersion } from "@/lib/api/repositories";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, LocationProbe, mockFetch } from "@/test/utils";

vi.mock("@/components/code/monaco-editors", () => ({
  CodeViewer: ({
    content,
    label,
    line,
  }: {
    content: string;
    label: string;
    line?: number | null;
  }) => (
    <pre aria-label={label} data-line={line ?? ""}>
      {content}
    </pre>
  ),
  DiffViewer: () => null,
}));

// React Flow needs layout APIs jsdom lacks; nodes are rendered as buttons instead.
vi.mock("@/features/repositories/graph-canvas", () => ({
  GraphCanvas: ({
    graph,
    focus,
    onNodeClick,
  }: {
    graph: CodeGraph;
    focus: string[];
    onNodeClick: (node: GraphNode) => void;
  }) => (
    <div data-testid="graph-canvas" data-focus={focus.join(",")}>
      {graph.nodes.map((node) => (
        <button key={node.id} type="button" onClick={() => onNodeClick(node)}>
          node {node.label}
        </button>
      ))}
    </div>
  ),
}));

const REPO = "0193b7c2-0000-7000-8000-0000000000c0";
const FILE_ID = "0193b7c2-0000-7000-8000-0000000000f1";

function version(overrides: Partial<RepositoryVersion> = {}): RepositoryVersion {
  return {
    id: "0193b7c2-0000-7000-8000-0000000000c1",
    repository_id: REPO,
    number: 1,
    status: "ready",
    stage: "ready",
    progress: 100,
    attempts: 1,
    error_code: null,
    error_message: null,
    commit_sha: null,
    content_hash: "cd".repeat(32),
    snapshot_bytes: 20480,
    deduplicated_from_id: null,
    stats: { files: 2, languages: { python: 2 }, symbols: { function: 3 }, edges: { CALLS: 4 } },
    embedding_model: "sentence-transformers/all-MiniLM-L6-v2",
    created_at: "2026-12-06T10:00:00Z",
    completed_at: "2026-12-06T10:00:09Z",
    ...overrides,
  };
}

function repository(latest: RepositoryVersion): Repository {
  return {
    id: REPO,
    organization_id: testWorkspace.organization_id,
    workspace_id: WORKSPACE_ID,
    name: "banking-api",
    source: { type: "sample", url: null, ref: null, sample: "banking-api", filename: null },
    latest_version: latest,
    current_version: latest.status === "ready" ? latest : null,
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
  };
}

const SERVICES = `def update_daily_limit(account, limit):\n    account.daily_limit = limit\n`;

const fileGraph: CodeGraph = {
  version_id: "0193b7c2-0000-7000-8000-0000000000c1",
  level: "file",
  nodes: [
    {
      id: FILE_ID,
      kind: "file",
      label: "accounts/services.py",
      path: "accounts/services.py",
      language: "python",
    },
    { id: "dependency:django", kind: "dependency", label: "django", path: null, language: null },
  ],
  edges: [
    {
      source: FILE_ID,
      target: "dependency:django",
      kind: "DEPENDS_ON",
      provenance: "static",
      confidence: 1,
    },
  ],
  truncated: true,
};

function renderPage(
  repo: () => Repository,
  initialPath = `/o/acme/w/default/repositories/${REPO}`,
) {
  const calls: string[] = [];
  const bodies: unknown[] = [];
  mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    const base = `/api/v1/knowledge/repositories/${REPO}`;
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({ ...testWorkspace, my_permissions: ["repository:read"] });
    if (url === base) return jsonResponse(repo());
    if (url === `${base}/tree`)
      return jsonResponse({
        version_id: "v",
        count: 2,
        skipped: { binary: 1 },
        files: [
          {
            path: "accounts/services.py",
            language: "python",
            role: "source",
            size: 80,
            line_count: 2,
            parse_status: "ok",
            parse_error_count: 0,
          },
          {
            path: "README.md",
            language: null,
            role: "docs",
            size: 20,
            line_count: 1,
            parse_status: "not_parsed",
            parse_error_count: 0,
          },
        ],
      });
    if (url === `${base}/files?path=accounts%2Fservices.py`)
      return jsonResponse({
        path: "accounts/services.py",
        language: "python",
        role: "source",
        size: 80,
        line_count: 2,
        parse_status: "ok",
        parse_error_count: 0,
        version_id: "v",
        sha256: "ab".repeat(32),
        content: SERVICES,
        symbols: [
          {
            id: "s1",
            kind: "function",
            name: "update_daily_limit",
            qualified_name: "accounts.services.update_daily_limit",
            path: "accounts/services.py",
            language: "python",
            start_line: 1,
            end_line: 2,
            signature: "def update_daily_limit(account, limit)",
            parent_id: null,
            details: {},
          },
        ],
      });
    if (url.startsWith(`${base}/graph?level=file`)) return jsonResponse(fileGraph);
    if (url.startsWith(`${base}/graph?level=symbol`))
      return jsonResponse({
        ...fileGraph,
        level: "symbol",
        truncated: false,
        nodes: [
          {
            id: "s1",
            kind: "function",
            label: "update_daily_limit",
            path: "accounts/services.py",
            language: "python",
            line: 1,
          },
        ],
        edges: [],
      });
    if (url === `${base}/search` && init.method === "POST") {
      bodies.push(jsonBody(init));
      return jsonResponse({
        version_id: "v",
        query: "daily limit",
        embedding_model: "sentence-transformers/all-MiniLM-L6-v2",
        embedding_simulated: false,
        results: [
          {
            score: 0.71234,
            kind: "symbol",
            path: "accounts/services.py",
            language: "python",
            start_line: 1,
            end_line: 2,
            snippet: "def update_daily_limit(account, limit):",
            symbol: {
              id: "s1",
              kind: "function",
              name: "update_daily_limit",
              qualified_name: "accounts.services.update_daily_limit",
              path: "accounts/services.py",
              language: "python",
              start_line: 1,
              end_line: 2,
              signature: "",
              parent_id: null,
              details: {},
            },
          },
        ],
      });
    }
    if (url === `${base}/summary`)
      return jsonResponse({
        repository_id: REPO,
        version_id: "v",
        version_number: 1,
        commit_sha: null,
        content_hash: "cd".repeat(32),
        languages: [{ language: "python", files: 2, lines: 3 }],
        counts: {
          files: 2,
          lines: 3,
          symbols: { function: 3 },
          edges: { CALLS: { static: 4, inferred: 1 }, IMPORTS: { static: 2, inferred: 0 } },
        },
        modules: [],
        endpoints: [
          {
            symbol_id: "e1",
            method: "PATCH",
            route: "/accounts/<id>/daily-limit",
            framework: "drf",
            handler: "AccountViewSet.daily_limit",
            path: "accounts/views.py",
            line: 40,
          },
        ],
        models: [],
        tests: { count: 0, files: [] },
        dependencies: [],
        entry_points: [],
        configuration_files: [],
        dead_code_candidates: [
          {
            symbol_id: "d1",
            kind: "function",
            name: "legacy",
            qualified_name: "accounts.legacy",
            path: "accounts/legacy.py",
            line: 3,
            inferred_references: 0,
            reason: "no static references",
          },
        ],
        parse_errors: [],
        skipped_files: {},
        limitations: [
          "Dynamic dispatch and reflection are not resolved.",
          "Cross-file router prefixes are not combined.",
        ],
      });
    if (url === `${base}/versions`) return jsonResponse([repo().latest_version]);
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(
    <>
      <RepositoryDetailPage />
      <LocationProbe />
    </>,
    {
      path: "/o/:orgSlug/w/:workspaceSlug/repositories/:repositoryId",
      initialPath,
      permissions: [],
    },
  );
  return { calls, bodies };
}

describe("RepositoryDetailPage", () => {
  it("opens files from the tree in the viewer, with their symbols", async () => {
    renderPage(() => repository(version()));
    expect(
      await screen.findByRole("heading", { level: 1, name: /banking-api/ }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("repository-counts")).toHaveTextContent(
      "2 files · 3 symbols · 4 edges",
    );
    const user = userEvent.setup();
    const tree = await screen.findByRole("navigation", { name: "Repository files" });
    await user.click(within(tree).getByRole("button", { name: "services.py" }));
    const viewer = await screen.findByLabelText("Contents of accounts/services.py");
    expect(viewer).toHaveTextContent("def update_daily_limit");
    const symbols = screen.getByRole("list", { name: "Symbols" });
    await user.click(
      within(symbols).getByRole("button", { name: /accounts.services.update_daily_limit/ }),
    );
    expect(screen.getByTestId("location")).toHaveTextContent("line=1&end=2");
    expect(screen.getByLabelText("Contents of accounts/services.py")).toHaveAttribute(
      "data-line",
      "1",
    );
  });

  it("draws the graph with a legend and the truncation notice, and focuses clicked nodes", async () => {
    const { calls } = renderPage(
      () => repository(version()),
      `/o/acme/w/default/repositories/${REPO}?tab=graph`,
    );
    expect(await screen.findByTestId("graph-canvas")).toBeInTheDocument();
    expect(screen.getByTestId("graph-truncated")).toHaveTextContent("limited to 500 nodes");
    const legend = screen.getByRole("list", { name: "Legend" });
    expect(legend).toHaveTextContent("File");
    expect(legend).toHaveTextContent("Dependency");
    expect(legend).toHaveTextContent("Static (verified)");
    expect(legend).toHaveTextContent("Inferred (heuristic)");

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "node accounts/services.py" }));
    await waitFor(() =>
      expect(calls).toContain(
        `GET /api/v1/knowledge/repositories/${REPO}/graph?level=symbol&depth=1&limit=500&focus=${FILE_ID}`,
      ),
    );
    expect(await screen.findByTestId("graph-focus")).toHaveTextContent("accounts/services.py");
    // A focused file is not a symbol-level node: its symbols are highlighted instead.
    await waitFor(() =>
      expect(screen.getByTestId("graph-canvas")).toHaveAttribute("data-focus", "s1"),
    );
  });

  it("searches code semantically and opens a result at its lines", async () => {
    const { bodies } = renderPage(
      () => repository(version()),
      `/o/acme/w/default/repositories/${REPO}?tab=search`,
    );
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Search code"), "daily limit");
    await user.click(screen.getByRole("button", { name: "Search" }));
    const result = await screen.findByTestId("search-result");
    expect(bodies[0]).toEqual({ query: "daily limit", top_k: 10 });
    expect(result).toHaveTextContent("accounts/services.py:1–2");
    expect(result).toHaveTextContent("accounts.services.update_daily_limit");
    expect(result).toHaveTextContent("score 0.712");
    await user.click(within(result).getByRole("button"));
    expect(screen.getByTestId("location")).toHaveTextContent(
      "tab=files&path=accounts%2Fservices.py&line=1&end=2",
    );
    expect(await screen.findByLabelText("Contents of accounts/services.py")).toBeInTheDocument();
  });

  it("summarizes endpoints, dead-code candidates, and the analysis limitations verbatim", async () => {
    renderPage(() => repository(version()), `/o/acme/w/default/repositories/${REPO}?tab=summary`);
    const endpoints = await screen.findByRole("table", { name: "API endpoints" });
    expect(screen.getByText(/CALLS 4 static · 1 inferred/)).toBeInTheDocument();
    expect(endpoints).toHaveTextContent("PATCH");
    expect(endpoints).toHaveTextContent("/accounts/<id>/daily-limit");
    expect(screen.getByRole("region", { name: "Dead-code candidates" })).toHaveTextContent(
      "Candidates only",
    );
    const limitations = screen.getByRole("list", { name: "Analysis limitations" });
    expect(
      within(limitations).getByText("Dynamic dispatch and reflection are not resolved."),
    ).toBeInTheDocument();
    expect(
      within(limitations).getByText("Cross-file router prefixes are not combined."),
    ).toBeInTheDocument();
  });

  it("follows the first indexing until it is ready", async () => {
    let polls = 0;
    renderPage(() => {
      polls += 1;
      return repository(
        polls < 2 ? version({ status: "processing", stage: "graph", progress: 60 }) : version(),
      );
    });
    expect(await screen.findByText("Indexing the first version…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: /Building the code graph/ })).toHaveAttribute(
      "aria-valuenow",
      "60",
    );
    expect(
      await screen.findByRole("navigation", { name: "Repository files" }, { timeout: 5000 }),
    ).toBeInTheDocument();
  }, 10_000);
});
