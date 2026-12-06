import { useQuery } from "@tanstack/react-query";

import { ErrorState, TableSkeleton } from "@/components/common/states";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatBytes, isIndexing } from "@/features/repositories/labels";
import { RepositoryProgress } from "@/features/repositories/repository-status";
import { type Repository, repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { formatDateTime } from "@/lib/utils";

export function VersionsTab({ repository }: { repository: Repository }) {
  const versions = useQuery({
    queryKey: repositoryKeys.versions(repository.id),
    queryFn: () => repositoriesApi.versions(repository.id),
    refetchInterval: (query) =>
      query.state.data?.some((version) => isIndexing(version.status)) ? 2000 : false,
  });
  if (versions.isPending)
    return (
      <Card className="p-0">
        <TableSkeleton rows={3} columns={5} />
      </Card>
    );
  if (versions.isError)
    return <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />;
  const byId = new Map(versions.data.map((version) => [version.id, version.number]));
  return (
    <Card className="overflow-hidden p-0">
      <Table aria-label="Versions">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>Status</TableHead>
            <TableHead>Snapshot</TableHead>
            <TableHead>Analysis</TableHead>
            <TableHead>Created</TableHead>
            <TableHead>Completed</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {versions.data.map((version) => (
            <TableRow key={version.id}>
              <TableCell className="align-top">
                <RepositoryProgress version={version} />
                {repository.current_version?.id === version.id && (
                  <p className="mt-1 text-[11px] text-success">Current version</p>
                )}
              </TableCell>
              <TableCell className="align-top text-xs">
                {version.commit_sha && (
                  <p>
                    commit <span className="font-mono">{version.commit_sha.slice(0, 12)}</span>
                  </p>
                )}
                {version.content_hash && (
                  <p>
                    content <span className="font-mono">{version.content_hash.slice(0, 12)}</span>
                  </p>
                )}
                {version.snapshot_bytes !== null && <p>{formatBytes(version.snapshot_bytes)}</p>}
                {version.deduplicated_from_id && (
                  <p className="text-muted-foreground">
                    Identical to version {byId.get(version.deduplicated_from_id) ?? "earlier"}; its
                    analysis is reused.
                  </p>
                )}
              </TableCell>
              <TableCell className="align-top text-xs">
                {version.status === "ready" ? (
                  <>
                    <p>{version.stats.files ?? 0} files</p>
                    {version.embedding_model && (
                      <p className="font-mono text-muted-foreground">{version.embedding_model}</p>
                    )}
                  </>
                ) : (
                  "—"
                )}
              </TableCell>
              <TableCell className="align-top text-xs whitespace-nowrap">
                {formatDateTime(version.created_at)}
              </TableCell>
              <TableCell className="align-top text-xs whitespace-nowrap">
                {formatDateTime(version.completed_at)}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}
