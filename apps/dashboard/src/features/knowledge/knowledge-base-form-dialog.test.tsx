import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { KnowledgeBaseFormDialog } from "@/features/knowledge/knowledge-base-form-dialog";
import type { KnowledgeBase } from "@/lib/api/knowledge";
import { WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const created: KnowledgeBase = {
  id: "0193b7c2-0000-7000-8000-00000000c0de",
  organization_id: "0193b7c2-0000-7000-8000-0000000000aa",
  workspace_id: WORKSPACE_ID,
  name: "Policies",
  description: "",
  embedding: {
    backend: "fastembed",
    model: "sentence-transformers/all-MiniLM-L6-v2",
    dimension: 384,
    simulated: false,
  },
  chunking: { strategy: "token", size: 200, overlap: 30, unit: "tokens", parent_size: null },
  score_threshold: 0.35,
  document_count: 0,
  ready_document_count: 0,
  chunk_count: 0,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:00:00Z",
};

function mockApi() {
  const bodies: unknown[] = [];
  mockFetch((_url, init) => {
    if (init.method === "POST" || init.method === "PATCH") {
      bodies.push(jsonBody(init));
      return jsonResponse(created, init.method === "POST" ? 201 : 200);
    }
    return jsonResponse([]);
  });
  return bodies;
}

describe("KnowledgeBaseFormDialog", () => {
  it("applies each strategy's default size, overlap, and unit, and creates the knowledge base", async () => {
    const bodies = mockApi();
    const user = userEvent.setup();
    renderWithQuery(
      <KnowledgeBaseFormDialog
        open
        onOpenChange={() => {}}
        workspaceId={WORKSPACE_ID}
        knowledgeBase={null}
      />,
    );
    expect(screen.getByLabelText("Chunk size (characters)")).toHaveValue("800");
    expect(screen.getByLabelText("Overlap (characters)")).toHaveValue("120");

    await user.click(screen.getByRole("combobox", { name: "Chunking strategy" }));
    await user.click(await screen.findByRole("option", { name: "Markdown headings" }));
    expect(screen.getByLabelText("Chunk size (characters)")).toHaveValue("1200");
    expect(screen.getByLabelText("Overlap (characters)")).toHaveValue("0");

    await user.click(screen.getByRole("combobox", { name: "Chunking strategy" }));
    await user.click(await screen.findByRole("option", { name: "Tokens" }));
    expect(screen.getByLabelText("Chunk size (tokens)")).toHaveValue("200");
    expect(screen.getByLabelText("Overlap (tokens)")).toHaveValue("30");

    // Client-side checks mirror the server's limits.
    await user.click(screen.getByRole("button", { name: /create knowledge base/i }));
    expect(screen.getByText("Give the knowledge base a name.")).toBeInTheDocument();
    const size = screen.getByLabelText("Chunk size (tokens)");
    await user.clear(size);
    await user.type(size, "4000");
    await user.type(screen.getByLabelText("Name"), "Policies");
    await user.click(screen.getByRole("button", { name: /create knowledge base/i }));
    expect(screen.getByText("Use 16 to 2048 tokens.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await user.clear(size);
    await user.type(size, "200");
    await user.type(screen.getByLabelText("Similarity threshold (optional)"), "0.4");
    await user.click(screen.getByRole("button", { name: /create knowledge base/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      workspace_id: WORKSPACE_ID,
      name: "Policies",
      description: "",
      chunking_strategy: "token",
      chunk_size: 200,
      chunk_overlap: 30,
      score_threshold: 0.4,
    });
  });

  it("edits only the changed fields and hides the fixed chunking settings", async () => {
    const bodies = mockApi();
    const user = userEvent.setup();
    renderWithQuery(
      <KnowledgeBaseFormDialog
        open
        onOpenChange={() => {}}
        workspaceId={WORKSPACE_ID}
        knowledgeBase={created}
      />,
    );
    expect(screen.queryByRole("combobox", { name: "Chunking strategy" })).not.toBeInTheDocument();
    const threshold = screen.getByLabelText("Similarity threshold (optional)");
    expect(threshold).toHaveValue("0.35");
    await user.clear(threshold);
    await user.type(threshold, "0.5");
    await user.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({ score_threshold: 0.5 });
  });
});
