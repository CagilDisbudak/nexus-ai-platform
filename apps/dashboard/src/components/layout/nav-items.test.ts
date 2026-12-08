import { describe, expect, it } from "vitest";

import { buildNavigation, findActive } from "@/components/layout/nav-items";
import { orgContextValue } from "@/test/org";

const titles = (areas: ReturnType<typeof buildNavigation>) => areas.map((area) => area.title);

describe("buildNavigation", () => {
  it("shows only areas the caller can use", () => {
    const areas = buildNavigation(orgContextValue([]));
    expect(titles(areas)).toEqual(["Workspace", "Governance", "Settings"]);
    expect(
      areas.find((area) => area.key === "governance")?.items.map((item) => item.label),
    ).toEqual(["Audit log"]);
  });

  it("groups modules into areas and honors workspace permissions and feature flags", () => {
    const org = orgContextValue(["model:read", "usage:read"]);
    const areas = buildNavigation(
      org,
      new Set(["agent:read", "workflow:read", "knowledge:query", "evaluation:read"]),
      new Map([["evaluations", false]]),
    );
    expect(titles(areas)).toEqual([
      "Workspace",
      "Agents",
      "Workflows",
      "Knowledge",
      "Models",
      "Governance",
      "Settings",
    ]);
    const labels = (key: string) =>
      areas.find((area) => area.key === key)?.items.map((item) => item.label);
    expect(labels("agents")).toEqual(["Agents", "Executions", "Skills"]);
    expect(labels("knowledge")).toEqual(["Knowledge"]);
    expect(labels("models")).toEqual(["Model providers", "LLM usage"]);
  });

  it("finds the area owning a path, preferring the longest match", () => {
    const areas = buildNavigation(orgContextValue([]), new Set(["agent:read", "workflow:read"]));
    const at = (path: string) => {
      const { area, item } = findActive(areas, path);
      return [area?.key, item?.label];
    };
    expect(at("/o/acme/w/default/executions/0193")).toEqual(["agents", "Executions"]);
    expect(at("/o/acme/w/default/workflow-runs/0193")).toEqual(["workflows", "Workflows"]);
    expect(at("/o/acme/settings/api-keys")).toEqual(["settings", "API keys"]);
    expect(at("/o/acme/w/default/overview")).toEqual(["workspace", "Overview"]);
    expect(at("/o/acme/unknown")).toEqual(["workspace", undefined]);
  });
});
