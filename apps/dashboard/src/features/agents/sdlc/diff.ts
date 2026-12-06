/** Splits a unified (git) diff into per-file patches with their change kind and line counts. */

export type ChangeKind = "added" | "deleted" | "modified" | "renamed";

export interface DiffFile {
  /** Path after the change (before it, for deleted files). */
  path: string;
  oldPath: string | null;
  kind: ChangeKind;
  additions: number;
  deletions: number;
  binary: boolean;
  /** The file's part of the diff, starting at its `diff --git` line. */
  patch: string;
}

function stripPrefix(value: string, prefix: "a/" | "b/"): string {
  return value.startsWith(prefix) ? value.slice(prefix.length) : value;
}

export function parseUnifiedDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = [];
  let current: DiffFile | null = null;
  let lines: string[] = [];
  // Inside hunks, "--- x" and "+++ x" are content lines, not file headers.
  let inHunk = false;
  const finish = () => {
    if (current) files.push({ ...current, patch: lines.join("\n") });
    current = null;
    lines = [];
  };
  for (const line of diff.split("\n")) {
    if (line.startsWith("diff --git ")) {
      finish();
      inHunk = false;
      const match = /^diff --git a\/(.+?) b\/(.+)$/.exec(line);
      const oldPath = match?.[1] ?? "";
      const newPath = match?.[2] ?? oldPath;
      current = {
        path: newPath,
        oldPath: oldPath !== newPath ? oldPath : null,
        kind: oldPath !== newPath ? "renamed" : "modified",
        additions: 0,
        deletions: 0,
        binary: false,
        patch: "",
      };
      lines.push(line);
      continue;
    }
    if (!current) continue;
    const file: DiffFile = current;
    lines.push(line);
    if (line.startsWith("@@")) inHunk = true;
    else if (inHunk) {
      if (line.startsWith("+")) file.additions += 1;
      else if (line.startsWith("-")) file.deletions += 1;
    } else if (line.startsWith("new file mode")) file.kind = "added";
    else if (line.startsWith("deleted file mode")) file.kind = "deleted";
    else if (line.startsWith("rename from ")) {
      file.kind = "renamed";
      file.oldPath = line.slice("rename from ".length);
    } else if (line.startsWith("rename to ")) file.path = line.slice("rename to ".length);
    else if (line.startsWith("Binary files ")) file.binary = true;
    else if (line.startsWith("--- ")) {
      const source = line.slice(4);
      if (source !== "/dev/null" && file.kind !== "renamed") file.oldPath = null;
      if (source === "/dev/null") file.kind = "added";
    } else if (line.startsWith("+++ ")) {
      const target = line.slice(4);
      if (target === "/dev/null") {
        file.kind = "deleted";
        file.path = file.oldPath ?? file.path;
      } else file.path = stripPrefix(target, "b/");
    }
  }
  finish();
  return files;
}
