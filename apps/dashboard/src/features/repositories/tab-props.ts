import type { Repository, RepositoryVersion } from "@/lib/api/repositories";

/** What every repository detail tab receives; reads use the current (newest ready) version. */
export interface RepositoryTabProps {
  repository: Repository;
  version: RepositoryVersion;
  /** The page's search parameters (`tab`, `path`, `line`, `end`, `impact`). */
  params: URLSearchParams;
  openFile: (path: string, line?: number | null, endLine?: number | null) => void;
  openImpact: (path: string) => void;
}
