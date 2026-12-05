import { describe, expect, it } from "vitest";

import { safeNext } from "@/lib/auth/redirect";
import { formatRelative, initials, slugify } from "@/lib/utils";

describe("safeNext", () => {
  it.each([
    [null, "/"],
    ["/o/acme/members", "/o/acme/members"],
    ["https://evil.example", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
  ])("maps %s to %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});

describe("formatting helpers", () => {
  it("slugifies names like the backend expects", () => {
    expect(slugify("Acme Financial, Inc.")).toBe("acme-financial-inc");
    expect(slugify("Ünïcödé Team")).toBe("unicode-team");
  });

  it("formats relative times", () => {
    const now = new Date("2026-12-05T12:00:00Z");
    expect(formatRelative("2026-12-05T11:59:50Z", now)).toBe("just now");
    expect(formatRelative("2026-12-05T10:00:00Z", now)).toBe("2 hours ago");
    expect(formatRelative(null, now)).toBe("never");
  });

  it("derives initials", () => {
    expect(initials("Ada Lovelace")).toBe("AL");
    expect(initials("grace")).toBe("GR");
  });
});
