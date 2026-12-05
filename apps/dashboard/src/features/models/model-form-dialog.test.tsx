import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ModelFormDialog } from "@/features/models/model-form-dialog";
import type { ModelDeployment, Provider } from "@/lib/api/gateway";
import { ORG_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, renderWithQuery } from "@/test/utils";

const provider: Provider = {
  id: "0193b7c2-0000-7000-8000-0000000000c2",
  name: "LM Studio",
  kind: "lm_studio",
  kind_label: "LM Studio",
  base_url: "http://host.docker.internal:1234/v1",
  is_local: true,
  max_data_classification: "restricted",
  timeout_seconds: 120,
  settings: {},
  enabled: true,
  has_credential: false,
  credential_hint: null,
  simulated: false,
  verified_integration: true,
  circuit: null,
  model_count: 1,
  created_at: "2026-12-05T10:00:00Z",
  updated_at: "2026-12-05T10:00:00Z",
};

const qwen: ModelDeployment = {
  id: "0193b7c2-0000-7000-8000-0000000000d1",
  alias: "qwen",
  display_name: "Qwen 3.6",
  provider_model: "qwen/qwen3.6-35b-a3b",
  provider: {
    id: provider.id,
    name: provider.name,
    kind: provider.kind,
    is_local: true,
    max_data_classification: "restricted",
    enabled: true,
  },
  supports_streaming: true,
  supports_tools: true,
  supports_structured_output: true,
  supports_vision: false,
  context_window: 8192,
  max_output_tokens: 2048,
  input_cost_per_million: "0",
  output_cost_per_million: "0",
  cost_basis: "operational_estimate",
  quality_score: 70,
  priority: 100,
  approved: true,
  enabled: true,
  rpm_limit: 60,
  max_retries: 2,
  default_reasoning_effort: "low",
  simulated: false,
  created_at: "2026-12-05T10:00:00Z",
  updated_at: "2026-12-05T10:00:00Z",
};

describe("ModelFormDialog", () => {
  it("clears the RPM limit and the default reasoning effort by sending null", async () => {
    const bodies: Record<string, unknown>[] = [];
    mockFetch((url, init) => {
      if (init.method === "PATCH" && url === `/api/v1/organizations/${ORG_ID}/models/${qwen.id}`) {
        bodies.push(jsonBody(init) as Record<string, unknown>);
        return jsonResponse({ ...qwen, rpm_limit: null, default_reasoning_effort: null });
      }
      return jsonResponse([]);
    });
    const user = userEvent.setup();
    renderWithQuery(
      <ModelFormDialog
        open
        onOpenChange={() => {}}
        organizationId={ORG_ID}
        providers={[provider]}
        model={qwen}
      />,
    );

    const rpm = screen.getByLabelText("RPM limit (optional)");
    expect(rpm).toHaveValue("60");
    await user.clear(rpm);
    await user.click(screen.getByRole("combobox", { name: "Default reasoning effort" }));
    await user.click(await screen.findByRole("option", { name: "Provider default" }));
    await user.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() => expect(bodies).toHaveLength(1));
    // Only the changed fields are sent, so the audit trail records exactly these two changes.
    expect(bodies[0]).toEqual({ rpm_limit: null, default_reasoning_effort: null });
  });
});
