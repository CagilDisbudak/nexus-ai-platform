import type { SkillFile, SkillVersionDetail } from "@/lib/api/agents";

export const SKILL_TEMPLATE = `---
name: my-skill
version: 1.0.0
description: What the skill helps an agent do.
allowed_tools: [knowledge_search]
security_classification: internal
---
# My skill

Step-by-step guidance for the agent.
`;

const FRONTMATTER = /^(\uFEFF?---[ \t]*\r?\n)([\s\S]*?)(\r?\n---[ \t]*(?:\r?\n|$))/;
const VERSION_LINE =
  /^(version:[ \t]*)(["']?)(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?\2([ \t]*(?:#.*)?)$/m;

/**
 * Raise the patch number on the frontmatter's `version:` line (1.2.0 → 1.2.1, 1.2.0-rc.1 → 1.2.1),
 * keeping the rest of the text exactly as written. Text without a recognizable version is unchanged.
 */
export function bumpPatchVersion(skillMd: string): string {
  const frontmatter = FRONTMATTER.exec(skillMd);
  if (!frontmatter) return skillMd;
  const [whole, open = "", body = "", close = ""] = frontmatter;
  const bumped = body.replace(
    VERSION_LINE,
    (
      _line,
      key: string,
      quote: string,
      major: string,
      minor: string,
      patch: string,
      tail: string,
    ) => `${key}${quote}${major}.${minor}.${Number(patch) + 1}${quote}${tail}`,
  );
  return open + bumped + close + skillMd.slice(whole.length);
}

/** The stored package as the starting point of its next version (patch number raised). */
export function nextVersionDraft(detail: SkillVersionDetail): {
  skillMd: string;
  files: SkillFile[];
} {
  return {
    skillMd: bumpPatchVersion(detail.skill_md),
    files: Object.entries(detail.file_contents)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([path, content]) => ({ path, content })),
  };
}
