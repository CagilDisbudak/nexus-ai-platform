/** Labels and client-side checks for repositories (mirroring the knowledge engine's code intelligence). */

import type {
  Repository,
  RepositoryVersion,
  RepositoryVersionStatus,
} from "@/lib/api/repositories";

export { formatBytes } from "@/features/knowledge/labels";

/** Bundled sample repositories (`examples/` in the knowledge engine image). */
export const SAMPLES = [
  {
    name: "banking-api",
    label: "Banking API (sample)",
    description:
      "Django REST API with accounts, transactions, and a daily transaction limit (synthetic data).",
    defaultName: "banking-api",
  },
] as const;

/** `NEXUS_KNOWLEDGE_CODE_MAX_ARCHIVE_BYTES` default; the server stays authoritative. */
export const MAX_ARCHIVE_BYTES = 50 * 1_048_576;
export const ARCHIVE_ACCEPT = ".zip,.tar.gz,.tgz";

export const STATUS_LABELS: Record<RepositoryVersionStatus, string> = {
  pending: "Queued",
  processing: "Indexing",
  ready: "Ready",
  failed: "Failed",
};

export const STAGE_LABELS: Record<string, string> = {
  queued: "Waiting for a worker",
  snapshot: "Fetching the snapshot",
  parse: "Parsing files",
  graph: "Building the code graph",
  embed: "Embedding for search",
  ready: "Ready",
  failed: "Failed",
};

export const SOURCE_LABELS = { git: "Git", archive: "Archive", sample: "Sample" } as const;

export function isIndexing(status: RepositoryVersionStatus | undefined): boolean {
  return status === "pending" || status === "processing";
}

/** The version a repository's status reflects: the newest one, in any status. */
export function statusVersion(repository: Repository): RepositoryVersion | null {
  return repository.latest_version ?? repository.current_version;
}

export function sourceDescription(repository: Repository): string {
  const { source } = repository;
  if (source.type === "git") return `${source.url ?? ""}${source.ref ? ` @ ${source.ref}` : ""}`;
  if (source.type === "sample") {
    const sample = SAMPLES.find((item) => item.name === source.sample);
    return sample?.label ?? `Sample ${source.sample ?? ""}`;
  }
  return source.filename ?? "Uploaded archive";
}

function sum(values: Record<string, number> | undefined): number | null {
  if (!values) return null;
  return Object.values(values).reduce((total, value) => total + value, 0);
}

/** File, symbol, and relationship counts of a ready version (null while unknown). */
export function versionCounts(version: RepositoryVersion | null): {
  files: number | null;
  symbols: number | null;
  edges: number | null;
} {
  const stats = version?.status === "ready" ? version.stats : undefined;
  return {
    files: typeof stats?.files === "number" ? stats.files : null,
    symbols: sum(stats?.symbols),
    edges: sum(stats?.edges),
  };
}

/** Languages of a ready version, most files first. */
export function versionLanguages(version: RepositoryVersion | null): string[] {
  const languages = version?.stats.languages ?? {};
  return Object.entries(languages)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([language]) => language);
}

/** A user-facing reason the archive will be rejected, or null when it may be uploaded. */
export function validateArchive(file: File | null): string | null {
  if (!file) return "Choose a .zip or .tar.gz archive.";
  const name = file.name.toLowerCase();
  if (!name.endsWith(".zip") && !name.endsWith(".tar.gz") && !name.endsWith(".tgz"))
    return "Upload a .zip or .tar.gz archive.";
  if (file.size === 0) return "The archive is empty.";
  if (file.size > MAX_ARCHIVE_BYTES) return "Archives are limited to 50 MiB.";
  return null;
}

/** The syntax rules of `nexus_knowledge.code.sources.validate_git_url` (the server also checks the host). */
export function validateGitUrl(value: string): string | null {
  const url = value.trim();
  if (!url) return "Enter the https:// URL of a public Git repository.";
  const control = [...url].some((char) => char.charCodeAt(0) < 0x20 || char.charCodeAt(0) === 0x7f);
  if (url.length > 2000 || /\s/.test(url) || control)
    return "The URL contains spaces or control characters, or is too long.";
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return "Enter an absolute https:// URL.";
  }
  if (parsed.protocol !== "https:" || !parsed.hostname)
    return "Git repositories must be absolute https:// URLs.";
  if (parsed.username || parsed.password)
    return "Remove the credentials: private repositories are not supported.";
  if (parsed.search || parsed.hash) return "Remove the query string or fragment.";
  if (parsed.pathname === "" || parsed.pathname === "/") return "The URL must name a repository.";
  return null;
}

// `nexus_knowledge.code.sources.GIT_REF`: no leading "-", no "..", no "//", no trailing "." or "/".
const GIT_REF = /^(?!-)(?!.*\.\.)(?!.*\/\/)[A-Za-z0-9._/-]{1,200}$/;

export function validateGitRef(value: string): string | null {
  const ref = value.trim();
  if (!ref) return null;
  if (!GIT_REF.test(ref) || /[./]$/.test(ref) || ref.endsWith(".lock"))
    return "Use a branch or tag name.";
  return null;
}

/** A repository name suggested from a Git URL or an archive file name. */
export function suggestName(source: string): string {
  const last =
    source
      .trim()
      .replace(/[?#].*$/, "")
      .replace(/\/+$/, "")
      .split("/")
      .pop() ?? "";
  return last
    .replace(/\.(git|zip|tgz|tar\.gz)$/i, "")
    .slice(0, 120)
    .trim();
}
