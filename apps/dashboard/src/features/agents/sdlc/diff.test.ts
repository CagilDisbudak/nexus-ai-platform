import { describe, expect, it } from "vitest";

import { parseUnifiedDiff } from "@/features/agents/sdlc/diff";

const DIFF = [
  "diff --git a/accounts/views.py b/accounts/views.py",
  "index 1111111..2222222 100644",
  "--- a/accounts/views.py",
  "+++ b/accounts/views.py",
  "@@ -1,3 +1,4 @@",
  " from rest_framework import views",
  "+from accounts.services import update_daily_limit",
  "--- a removed line that looks like a header",
  " class AccountView(views.APIView):",
  "diff --git a/accounts/tests/test_limit.py b/accounts/tests/test_limit.py",
  "new file mode 100644",
  "index 0000000..3333333",
  "--- /dev/null",
  "+++ b/accounts/tests/test_limit.py",
  "@@ -0,0 +1,2 @@",
  "+def test_limit():",
  "+    assert True",
  "diff --git a/old.txt b/old.txt",
  "deleted file mode 100644",
  "--- a/old.txt",
  "+++ /dev/null",
  "@@ -1 +0,0 @@",
  "-gone",
  "diff --git a/a.md b/docs/a.md",
  "similarity index 100%",
  "rename from a.md",
  "rename to docs/a.md",
].join("\n");

describe("parseUnifiedDiff", () => {
  it("splits a git diff into files with their change kind and line counts", () => {
    const files = parseUnifiedDiff(DIFF);
    expect(
      files.map(({ path, oldPath, kind, additions, deletions }) => ({
        path,
        oldPath,
        kind,
        additions,
        deletions,
      })),
    ).toEqual([
      { path: "accounts/views.py", oldPath: null, kind: "modified", additions: 1, deletions: 1 },
      {
        path: "accounts/tests/test_limit.py",
        oldPath: null,
        kind: "added",
        additions: 2,
        deletions: 0,
      },
      { path: "old.txt", oldPath: null, kind: "deleted", additions: 0, deletions: 1 },
      { path: "docs/a.md", oldPath: "a.md", kind: "renamed", additions: 0, deletions: 0 },
    ]);
    expect(files[0]?.patch.startsWith("diff --git a/accounts/views.py")).toBe(true);
    expect(files[0]?.patch).toContain("+from accounts.services import update_daily_limit");
  });

  it("returns no files for an empty diff", () => {
    expect(parseUnifiedDiff("")).toEqual([]);
  });
});
