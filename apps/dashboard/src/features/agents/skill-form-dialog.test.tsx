import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SkillFormDialog } from "@/features/agents/skill-form-dialog";
import { bumpPatchVersion } from "@/features/agents/skill-markdown";
import type { Skill, SkillVersionDetail } from "@/lib/api/agents";
import { WORKSPACE_ID } from "@/test/org";
import { jsonBody, jsonResponse, mockFetch, problemResponse, renderWithQuery } from "@/test/utils";

// Comments and extra frontmatter keys must survive: the draft is the text exactly as submitted.
const SKILL_MD = `---
name: triage
# Bump on every behavior change.
version: "1.2.0"
description: "Triage: classify tickets"
allowed_tools: [knowledge_search]
owner: support-team
---
# Triage
Classify the ticket. See docs/checklist.md.
`;

const version: SkillVersionDetail = {
  id: "0193b7c2-0000-7000-8000-0000000000b2",
  skill_id: "0193b7c2-0000-7000-8000-0000000000b1",
  version: "1.2.0",
  description: "Triage: classify tickets",
  allowed_tools: ["knowledge_search"],
  security_classification: "internal",
  input_schema: null,
  output_schema: null,
  instructions: "# Triage\nClassify the ticket. See docs/checklist.md.",
  skill_md: SKILL_MD,
  files: ["scripts/check.sh", "docs/checklist.md"],
  warnings: [],
  content_hash: "ab".repeat(32),
  created_at: "2026-12-06T10:00:00Z",
  file_contents: { "scripts/check.sh": "echo check", "docs/checklist.md": "- [ ] Category" },
};

const skill: Skill = {
  id: version.skill_id,
  workspace_id: WORKSPACE_ID,
  name: "triage",
  description: version.description,
  latest_version: version,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:00:00Z",
};

const DETAIL_URL = `/api/v1/agents/skills/${skill.id}/versions/${version.id}`;

describe("SkillFormDialog", () => {
  it("validates a package and shows errors and warnings before saving", async () => {
    const requests: { url: string; body: unknown }[] = [];
    mockFetch((url, init) => {
      requests.push({ url, body: jsonBody(init) });
      return jsonResponse({
        valid: false,
        errors: ["version must be a semantic version such as 1.0.0."],
        warnings: ["scripts/run.sh is stored for review and is never executed by NexusAI."],
        metadata: null,
      });
    });
    const user = userEvent.setup();
    renderWithQuery(
      <SkillFormDialog open onOpenChange={() => {}} workspaceId={WORKSPACE_ID} skill={null} />,
    );
    await user.click(screen.getByRole("button", { name: "Add file" }));
    await user.type(screen.getByLabelText("File 1 path"), "scripts/run.sh");
    await user.type(screen.getByLabelText("File 1 content"), "echo hi");
    await user.click(screen.getByRole("button", { name: "Validate" }));
    const result = await screen.findByRole("status", { name: "Validation result" });
    expect(result).toHaveTextContent("version must be a semantic version");
    expect(result).toHaveTextContent("never executed");
    expect(requests).toHaveLength(1);
    expect(requests[0]?.url).toBe("/api/v1/agents/skills/validate");
    expect(requests[0]?.body).toMatchObject({
      files: [{ path: "scripts/run.sh", content: "echo hi" }],
    });
  });

  it("prefills a new version from the stored SKILL.md and files, with the patch number raised", async () => {
    const bodies: unknown[] = [];
    mockFetch((url, init) => {
      if (init.method === "POST" && url === `/api/v1/agents/skills/${skill.id}/versions`) {
        bodies.push(jsonBody(init));
        return jsonResponse({ ...version, version: "1.2.1" }, 201);
      }
      if (url === DETAIL_URL) return jsonResponse(version);
      return jsonResponse([]);
    });
    renderWithQuery(
      <SkillFormDialog open onOpenChange={() => {}} workspaceId={WORKSPACE_ID} skill={skill} />,
    );
    const textarea = await screen.findByLabelText("SKILL.md");
    const expected = SKILL_MD.replace('version: "1.2.0"', 'version: "1.2.1"');
    expect(textarea).toHaveValue(expected);
    expect(screen.getByLabelText("File 1 path")).toHaveValue("docs/checklist.md");
    expect(screen.getByLabelText("File 2 path")).toHaveValue("scripts/check.sh");
    expect(screen.getByLabelText("File 2 content")).toHaveValue("echo check");

    await userEvent.setup().click(screen.getByRole("button", { name: /create version/i }));
    await waitFor(() =>
      expect(bodies).toEqual([
        {
          skill_md: expected,
          files: [
            { path: "docs/checklist.md", content: "- [ ] Category" },
            { path: "scripts/check.sh", content: "echo check" },
          ],
        },
      ]),
    );
  });

  it("explains when the latest version cannot be loaded", async () => {
    mockFetch((url) =>
      url === DETAIL_URL
        ? problemResponse(404, { code: "not_found", title: "Not found", detail: "Not found." })
        : jsonResponse([]),
    );
    renderWithQuery(
      <SkillFormDialog open onOpenChange={() => {}} workspaceId={WORKSPACE_ID} skill={skill} />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
    expect(screen.queryByLabelText("SKILL.md")).not.toBeInTheDocument();
  });
});

describe("bumpPatchVersion", () => {
  it("raises only the frontmatter version and keeps everything else", () => {
    expect(bumpPatchVersion("---\nname: a\nversion: 1.2.9\n---\nversion: 1.0.0 in prose\n")).toBe(
      "---\nname: a\nversion: 1.2.10\n---\nversion: 1.0.0 in prose\n",
    );
    expect(bumpPatchVersion("---\nversion: '2.0.0-rc.1' # next\n---\nx")).toBe(
      "---\nversion: '2.0.1' # next\n---\nx",
    );
    expect(bumpPatchVersion("---\r\nversion: 0.1.0\r\n---\r\nbody")).toBe(
      "---\r\nversion: 0.1.1\r\n---\r\nbody",
    );
    expect(bumpPatchVersion("no frontmatter, version: 1.0.0")).toBe(
      "no frontmatter, version: 1.0.0",
    );
    expect(bumpPatchVersion("---\nversion: one\n---\n")).toBe("---\nversion: one\n---\n");
  });
});
