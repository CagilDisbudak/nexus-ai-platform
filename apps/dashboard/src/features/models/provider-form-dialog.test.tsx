import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { ProviderFormDialog } from "@/features/models/provider-form-dialog";
import type { Provider } from "@/lib/api/gateway";
import { ORG_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const openai: Provider = {
  id: "0193b7c2-0000-7000-8000-0000000000c1",
  name: "OpenAI",
  kind: "openai",
  kind_label: "OpenAI",
  base_url: null,
  is_local: false,
  max_data_classification: "internal",
  timeout_seconds: 60,
  settings: { circuit_failure_threshold: 4 },
  enabled: true,
  has_credential: true,
  credential_hint: "…abcd",
  simulated: false,
  verified_integration: false,
  circuit: null,
  model_count: 2,
  created_at: "2026-12-05T10:00:00Z",
  updated_at: "2026-12-05T10:00:00Z",
};

function Harness({ provider }: { provider: Provider | null }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Reopen
      </button>
      <ProviderFormDialog
        open={open}
        onOpenChange={setOpen}
        organizationId={ORG_ID}
        provider={provider}
      />
    </>
  );
}

function mockProviderApi() {
  const bodies: Record<string, unknown>[] = [];
  const spy = mockFetch((url, init) => {
    if (
      init.method === "PATCH" &&
      url === `/api/v1/organizations/${ORG_ID}/model-providers/${openai.id}`
    ) {
      bodies.push(jsonBody(init) as Record<string, unknown>);
      return jsonResponse(openai);
    }
    if (init.method === "POST" && url === `/api/v1/organizations/${ORG_ID}/model-providers`) {
      bodies.push(jsonBody(init) as Record<string, unknown>);
      return jsonResponse({ ...openai, kind: "deterministic", name: "Simulated" }, 201);
    }
    return jsonResponse([]);
  });
  return { spy, bodies };
}

describe("ProviderFormDialog", () => {
  it("never prefills the stored API key and keeps it when the field stays empty", async () => {
    const { bodies } = mockProviderApi();
    const user = userEvent.setup();
    renderWithQuery(<Harness provider={openai} />);

    const key = screen.getByLabelText("Replace API key");
    expect(key).toHaveValue("");
    expect(key).toHaveAttribute("type", "password");
    expect(
      screen.getByText("A key ending in …abcd is stored. Leave empty to keep it."),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Remove the stored key" })).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).not.toHaveProperty("api_key");
    expect(bodies[0]).not.toHaveProperty("clear_api_key");
    expect(bodies[0]).toEqual({
      name: "OpenAI",
      base_url: null,
      max_data_classification: "internal",
      timeout_seconds: 60,
      settings: { circuit_failure_threshold: 4 },
      enabled: true,
    });
  });

  it("clears the stored key only when asked, and a new key replaces it", async () => {
    const { bodies } = mockProviderApi();
    const user = userEvent.setup();
    renderWithQuery(<Harness provider={openai} />);

    await user.click(screen.getByRole("checkbox", { name: "Remove the stored key" }));
    await user.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ clear_api_key: true });
    expect(bodies[0]).not.toHaveProperty("api_key");

    // Reopening resets the form: nothing typed earlier survives.
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Reopen" }));
    const key = await screen.findByLabelText("Replace API key");
    expect(key).toHaveValue("");
    const clear = screen.getByRole("checkbox", { name: "Remove the stored key" });
    expect(clear).not.toBeChecked();

    await user.type(key, "sk-new-secret-1234");
    expect(clear).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toMatchObject({ api_key: "sk-new-secret-1234" });
    expect(bodies[1]).not.toHaveProperty("clear_api_key");
  });

  it("sends null for an emptied custom base URL, which restores the default endpoint", async () => {
    const { bodies } = mockProviderApi();
    const user = userEvent.setup();
    renderWithQuery(
      <Harness provider={{ ...openai, base_url: "https://llm-proxy.example.com/v1" }} />,
    );

    const baseUrl = screen.getByLabelText("Base URL (optional)");
    expect(baseUrl).toHaveValue("https://llm-proxy.example.com/v1");
    await user.clear(baseUrl);
    await user.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ base_url: null });
  });

  it("validates and creates a deterministic provider with fault injection settings", async () => {
    const { bodies } = mockProviderApi();
    const user = userEvent.setup();
    renderWithQuery(<Harness provider={null} />);

    expect(screen.queryByLabelText(/API key/)).not.toBeInTheDocument();
    expect(screen.getByText("Fault injection")).toBeInTheDocument();
    const latency = screen.getByLabelText("Added latency (ms)");
    await user.clear(latency);
    await user.type(latency, "70000");
    await user.click(screen.getByRole("button", { name: /add provider/i }));

    expect(screen.getByText("Give the provider a name.")).toBeInTheDocument();
    expect(screen.getByText("Use 0–60000 ms.")).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await user.type(screen.getByLabelText("Name"), "Simulated");
    await user.clear(latency);
    await user.type(latency, "250");
    const count = screen.getByLabelText("N (failure count)");
    await user.clear(count);
    await user.type(count, "2");
    await user.click(screen.getByRole("button", { name: /add provider/i }));

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      kind: "deterministic",
      name: "Simulated",
      max_data_classification: "restricted",
      timeout_seconds: 60,
      enabled: true,
      settings: {
        failure_mode: "none",
        failure_error: "unavailable",
        failure_count: 2,
        latency_ms: 250,
        chunk_delay_ms: 15,
      },
    });
  });
});
