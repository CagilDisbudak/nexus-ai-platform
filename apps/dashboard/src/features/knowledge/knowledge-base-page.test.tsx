import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { KnowledgeBasePage } from "@/features/knowledge/knowledge-base-page";
import type { DocumentVersion, KnowledgeBase, KnowledgeDocument } from "@/lib/api/knowledge";
import { renderOrgRoute, testWorkspace, WORKSPACE_ID } from "@/test/org";
import { jsonResponse, mockFetch } from "@/test/utils";

const KB_ID = "0193b7c2-0000-7000-8000-00000000c0de";

const kb: KnowledgeBase = {
  id: KB_ID,
  organization_id: testWorkspace.organization_id,
  workspace_id: WORKSPACE_ID,
  name: "Policies",
  description: "Customer-facing policies",
  embedding: {
    backend: "deterministic",
    model: "nexus/deterministic-hashing-v1",
    dimension: 256,
    simulated: true,
  },
  chunking: { strategy: "markdown", size: 1200, overlap: 0, unit: "characters", parent_size: null },
  score_threshold: 0.15,
  document_count: 1,
  ready_document_count: 0,
  chunk_count: 0,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:00:00Z",
};

function version(overrides: Partial<DocumentVersion> = {}): DocumentVersion {
  return {
    id: "0193b7c2-0000-7000-8000-0000000000e1",
    document_id: "0193b7c2-0000-7000-8000-0000000000d1",
    version_number: 1,
    filename: "refund-policy.md",
    media_type: "text/markdown",
    size_bytes: 512,
    content_hash: "ab".repeat(32),
    status: "processing",
    stage: "embedding",
    progress: 60,
    attempts: 1,
    chunk_count: 0,
    character_count: 0,
    page_count: null,
    error_code: null,
    error_message: null,
    created_at: "2026-12-06T10:00:00Z",
    completed_at: null,
    ...overrides,
  };
}

function documentWith(latest: DocumentVersion): KnowledgeDocument {
  return {
    id: latest.document_id,
    knowledge_base_id: KB_ID,
    workspace_id: WORKSPACE_ID,
    title: "Refund policy",
    current_version: latest.status === "ready" ? latest : null,
    latest_version: latest,
    created_at: "2026-12-06T10:00:00Z",
    updated_at: "2026-12-06T10:00:00Z",
  };
}

function renderPage(
  listing: () => KnowledgeDocument[],
  extra?: (url: string, init: RequestInit) => Response | null,
) {
  const calls: string[] = [];
  const fetchSpy = mockFetch((url, init) => {
    calls.push(`${init.method ?? "GET"} ${url}`);
    const handled = extra?.(url, init);
    if (handled) return handled;
    if (url === `/api/v1/workspaces/${WORKSPACE_ID}`)
      return jsonResponse({
        ...testWorkspace,
        my_permissions: ["knowledge:read", "knowledge:manage", "knowledge:query"],
      });
    if (url === `/api/v1/knowledge/bases/${KB_ID}`) return jsonResponse(kb);
    if (url.startsWith(`/api/v1/knowledge/bases/${KB_ID}/documents`)) {
      const results = listing();
      return jsonResponse({ count: results.length, results });
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  renderOrgRoute(<KnowledgeBasePage />, {
    path: "/o/:orgSlug/w/:workspaceSlug/knowledge/:knowledgeBaseId",
    initialPath: `/o/acme/w/default/knowledge/${KB_ID}`,
    permissions: [],
  });
  return { calls, fetchSpy };
}

describe("KnowledgeBasePage", () => {
  it("shows ingestion progress and polls until the document is ready", async () => {
    let polls = 0;
    renderPage(() => {
      polls += 1;
      return [
        documentWith(
          polls < 2
            ? version()
            : version({ status: "ready", stage: "ready", progress: 100, chunk_count: 3 }),
        ),
      ];
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    expect(screen.getByText("Simulated embeddings")).toBeInTheDocument();
    const progress = await screen.findByRole("progressbar", { name: /Embedding/ });
    expect(progress).toHaveAttribute("aria-valuenow", "60");
    expect(screen.getByText("Embedding · 60%")).toBeInTheDocument();

    await waitFor(() => expect(screen.getByText("Ready")).toBeInTheDocument(), { timeout: 5000 });
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    const row = screen.getByRole("row", { name: /Refund policy/ });
    expect(within(row).getByText("3")).toBeInTheDocument();
  });

  it("shows failures with their error code", async () => {
    renderPage(() => [
      documentWith(
        version({
          status: "failed",
          stage: "failed",
          error_code: "no_text",
          error_message: "No text could be extracted.",
        }),
      ),
    ]);
    expect(await screen.findByText("Failed")).toBeInTheDocument();
    expect(screen.getByText("no_text")).toBeInTheDocument();
    expect(screen.getByText("No text could be extracted.")).toBeInTheDocument();
  });

  it("checks files before uploading and reports deduplicated content", async () => {
    const uploads: FormData[] = [];
    const ready = version({ status: "ready", stage: "ready", progress: 100, chunk_count: 3 });
    renderPage(
      () => [documentWith(ready)],
      (url, init) => {
        if (init.method === "POST" && url === `/api/v1/knowledge/bases/${KB_ID}/documents`) {
          uploads.push(init.body as FormData);
          return jsonResponse({
            document: documentWith(ready),
            version: ready,
            deduplicated: true,
          });
        }
        return null;
      },
    );
    const user = userEvent.setup({ applyAccept: false });
    const input = await screen.findByLabelText("Choose files to upload");
    await user.upload(input, [
      new File(["MZ"], "tool.exe"),
      new File(["# Policy"], "copy.md", { type: "text/markdown" }),
    ]);
    const list = await screen.findByRole("list", { name: "Uploads" });
    expect(within(list).getByText(/Unsupported file type/)).toBeInTheDocument();
    expect(
      await within(list).findByText("Identical content already uploaded as “Refund policy”."),
    ).toBeInTheDocument();
    expect(uploads).toHaveLength(1);
    expect((uploads[0]?.get("file") as File).name).toBe("copy.md");
  });
});
