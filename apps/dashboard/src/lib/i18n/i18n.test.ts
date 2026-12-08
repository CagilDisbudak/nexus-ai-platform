import { describe, expect, it } from "vitest";

import { buildNavigation } from "@/components/layout/nav-items";
import { STATUS_LABELS } from "@/features/agents/labels";
import { createI18n, translate } from "@/lib/i18n";
import { tr } from "@/lib/i18n/tr";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";
import { orgContextValue } from "@/test/org";

const sources = import.meta.glob<string>(["/src/**/*.{ts,tsx}", "!/src/**/*.test.{ts,tsx}"], {
  query: "?raw",
  import: "default",
  eager: true,
});

/** Every English literal passed to `t()` or `tp()` anywhere in the dashboard. */
function literals(): Set<string> {
  const found = new Set<string>();
  const quoted = String.raw`"((?:[^"\\]|\\.)*)"`;
  const single = new RegExp(String.raw`\bt\(\s*` + quoted, "g");
  const plural = new RegExp(
    String.raw`\btp\(\s*[^,]+?,\s*` + quoted + String.raw`\s*,\s*` + quoted,
    "g",
  );
  for (const source of Object.values(sources)) {
    for (const match of source.matchAll(single)) found.add(JSON.parse(`"${match[1]}"`) as string);
    for (const match of source.matchAll(plural)) {
      found.add(JSON.parse(`"${match[1]}"`) as string);
      found.add(JSON.parse(`"${match[2]}"`) as string);
    }
  }
  return found;
}

describe("i18n", () => {
  it("falls back to English and fills placeholders", () => {
    expect(translate("en", "Checked {time}", { time: "now" })).toBe("Checked now");
    expect(translate("tr", "Checked {time}", { time: "az önce" })).toBe("Son kontrol az önce");
    expect(translate("tr", "A string nobody translated")).toBe("A string nobody translated");
  });

  it("formats counts and numbers for the locale", () => {
    const en = createI18n("en");
    const turkish = createI18n("tr");
    expect(en.tp(1, "{count} member", "{count} members")).toBe("1 member");
    expect(en.tp(1200, "{count} member", "{count} members")).toBe("1,200 members");
    expect(turkish.tp(1200, "{count} member", "{count} members")).toBe("1.200 üye");
    expect(turkish.relative(new Date(Date.now() - 5_000).toISOString())).toBe("az önce");
  });

  it("has a Turkish entry for every literal passed to t() and tp()", () => {
    const found = literals();
    expect(found.size).toBeGreaterThan(100);
    expect([...found].filter((text) => !(text in tr))).toEqual([]);
  });

  it("has a Turkish entry for labels shown through variables", () => {
    const everything = orgContextValue([
      "model:read",
      "model:invoke",
      "usage:read",
      "agent:read",
      "memory:read",
      "workflow:read",
      "integration:read",
      "knowledge:read",
      "evaluation:read",
      "repository:read",
      "approval:read",
      "service_account:read",
    ]);
    const labels = buildNavigation(everything).flatMap((area) => [
      area.title,
      ...area.items.map((item) => item.label),
    ]);
    const dynamic = [
      ...labels,
      ...Object.values(STATUS_LABELS),
      ...Object.values(CLASSIFICATION_LABELS),
    ];
    expect(dynamic.filter((text) => !(text in tr))).toEqual([]);
  });

  it("keeps placeholders intact in every translation", () => {
    const names = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const [english, turkish] of Object.entries(tr))
      expect(names(turkish), english).toEqual(names(english));
  });
});
