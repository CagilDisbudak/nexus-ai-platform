import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ConnectRepositoryDialog } from "@/features/repositories/connect-repository-dialog";
import type { Repository, RepositoryAccepted, RepositoryVersion } from "@/lib/api/repositories";
import { WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse, renderWithQuery } from "@/test/utils";

const REPO_ID = "0193b7c2-0000-7000-8000-0000000000c0";

const version: RepositoryVersion = {
  id: "0193b7c2-0000-7000-8000-0000000000c1",
  repository_id: REPO_ID,
  number: 1,
  status: "pending",
  stage: "queued",
  progress: 0,
  attempts: 0,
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
};

function accepted(name: string, source: Repository["source"]): RepositoryAccepted {
  return {
    repository: {
      id: REPO_ID,
      organization_id: "0193b7c2-0000-7000-8000-0000000000aa",
      workspace_id: WORKSPACE_ID,
      name,
      source,
      latest_version: version,
      current_version: null,
      created_at: "2026-12-06T10:00:00Z",
      updated_at: "2026-12-06T10:00:00Z",
    },
    version,
  };
}

const SOURCE = {
  type: "sample" as const,
  url: null,
  ref: null,
  sample: "banking-api",
  filename: null,
};

function renderDialog(
  respond: (init: RequestInit) => Response = () =>
    jsonResponse(accepted("banking-api", SOURCE), 202),
) {
  const requests: RequestInit[] = [];
  mockFetch((url, init) => {
    if (url === "/api/v1/knowledge/repositories" && init.method === "POST") {
      requests.push(init);
      return respond(init);
    }
    return jsonResponse({ detail: "unexpected" }, 404);
  });
  const onOpenChange = vi.fn();
  const onConnected = vi.fn();
  renderWithQuery(
    <ConnectRepositoryDialog
      open
      onOpenChange={onOpenChange}
      workspaceId={WORKSPACE_ID}
      onConnected={onConnected}
    />,
  );
  return { requests, onOpenChange, onConnected };
}

describe("ConnectRepositoryDialog", () => {
  it("connects the bundled sample with a prefilled name", async () => {
    const { requests, onConnected, onOpenChange } = renderDialog();
    const user = userEvent.setup();
    expect(screen.getByRole("radio", { name: /Bundled sample/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Banking API \(sample\)/ })).toBeChecked();
    expect(screen.getByLabelText("Name")).toHaveValue("banking-api");

    await user.click(screen.getByRole("button", { name: "Connect repository" }));
    await waitFor(() => expect(onConnected).toHaveBeenCalledOnce());
    expect(jsonBody(requests[0])).toEqual({
      workspace_id: WORKSPACE_ID,
      name: "banking-api",
      source: { type: "sample", name: "banking-api" },
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("checks Git URLs like the server and sends the optional ref", async () => {
    const { requests, onConnected } = renderDialog(() =>
      jsonResponse(accepted("payments", { ...SOURCE, type: "git", sample: null }), 202),
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("radio", { name: /Git URL/ }));
    const url = screen.getByLabelText("Repository URL");
    const submit = screen.getByRole("button", { name: "Connect repository" });

    await user.click(submit);
    expect(
      screen.getByText("Enter the https:// URL of a public Git repository."),
    ).toBeInTheDocument();
    expect(screen.getByText("Give the repository a name.")).toBeInTheDocument();

    await user.type(url, "http://example.com/org/payments.git");
    await user.click(submit);
    expect(
      screen.getByText("Git repositories must be absolute https:// URLs."),
    ).toBeInTheDocument();

    await user.clear(url);
    await user.type(url, "https://user:token@example.com/org/payments.git");
    await user.click(submit);
    expect(screen.getByText(/Remove the credentials/)).toBeInTheDocument();

    await user.clear(url);
    await user.type(url, "https://example.com/org/payments.git");
    // The name follows the URL until it is edited.
    expect(screen.getByLabelText("Name")).toHaveValue("payments");
    await user.type(screen.getByLabelText("Branch or tag (optional)"), "../main");
    await user.click(submit);
    expect(screen.getByText("Use a branch or tag name.")).toBeInTheDocument();
    expect(requests).toHaveLength(0);

    await user.clear(screen.getByLabelText("Branch or tag (optional)"));
    await user.type(screen.getByLabelText("Branch or tag (optional)"), "release/1.2");
    await user.click(submit);
    await waitFor(() => expect(onConnected).toHaveBeenCalledOnce());
    expect(jsonBody(requests[0])).toEqual({
      workspace_id: WORKSPACE_ID,
      name: "payments",
      source: { type: "git", url: "https://example.com/org/payments.git", ref: "release/1.2" },
    });
  });

  it("uploads an archive as multipart after checking its type and size", async () => {
    const { requests, onConnected } = renderDialog(() =>
      jsonResponse(
        accepted("shop", { ...SOURCE, type: "archive", sample: null, filename: "shop.tar.gz" }),
        202,
      ),
    );
    const user = userEvent.setup({ applyAccept: false });
    await user.click(screen.getByRole("radio", { name: /Archive upload/ }));
    const submit = screen.getByRole("button", { name: "Connect repository" });

    await user.click(submit);
    expect(screen.getByText("Choose a .zip or .tar.gz archive.")).toBeInTheDocument();

    const input = screen.getByLabelText("Archive");
    await user.upload(input, new File(["rar"], "shop.rar"));
    await user.click(submit);
    expect(screen.getByText("Upload a .zip or .tar.gz archive.")).toBeInTheDocument();

    const huge = new File(["x"], "shop.zip");
    Object.defineProperty(huge, "size", { value: 51 * 1_048_576 });
    await user.upload(input, huge);
    await user.click(submit);
    expect(screen.getByText("Archives are limited to 50 MiB.")).toBeInTheDocument();
    expect(requests).toHaveLength(0);

    const archive = new File(["archive"], "shop.tar.gz", { type: "application/gzip" });
    await user.upload(input, archive);
    expect(screen.getByTestId("archive-name")).toHaveTextContent("shop.tar.gz");
    expect(screen.getByLabelText("Name")).toHaveValue("shop");
    await user.click(submit);
    await waitFor(() => expect(onConnected).toHaveBeenCalledOnce());
    const body = requests[0]?.body;
    expect(body).toBeInstanceOf(FormData);
    const form = body as FormData;
    expect(form.get("workspace_id")).toBe(WORKSPACE_ID);
    expect(form.get("name")).toBe("shop");
    expect((form.get("file") as File).name).toBe("shop.tar.gz");
  });

  it("shows server-side problems on the matching field", async () => {
    renderDialog(() =>
      problemResponse(409, {
        code: "conflict",
        detail: "A repository named 'banking-api' already exists here.",
      }),
    );
    await userEvent.setup().click(screen.getByRole("button", { name: "Connect repository" }));
    expect(
      await screen.findByText("A repository named 'banking-api' already exists here."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveAttribute("aria-invalid", "true");
  });
});
