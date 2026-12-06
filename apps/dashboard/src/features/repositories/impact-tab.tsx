import { useQuery } from "@tanstack/react-query";
import { RadarIcon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useId, useState } from "react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { RepositoryTabProps } from "@/features/repositories/tab-props";
import { type ImpactItem, repositoriesApi, repositoryKeys } from "@/lib/api/repositories";

function ItemsTable({
  items,
  label,
  openFile,
  empty,
}: {
  items: ImpactItem[];
  label: string;
  openFile: RepositoryTabProps["openFile"];
  empty: string;
}) {
  if (items.length === 0) return <p className="px-6 pb-4 text-sm text-muted-foreground">{empty}</p>;
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Name</TableHead>
          <TableHead>Location</TableHead>
          <TableHead>Distance</TableHead>
          <TableHead>Via</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.id}>
            <TableCell className="max-w-72">
              <Badge variant="outline" className="mr-1.5">
                {item.kind}
              </Badge>
              <span className="font-mono text-xs" title={item.qualified_name ?? item.name}>
                {item.qualified_name ?? item.name}
              </span>
            </TableCell>
            <TableCell>
              <button
                type="button"
                className="font-mono text-xs underline-offset-2 hover:underline"
                onClick={() => openFile(item.path, item.line)}
              >
                {item.path}
                {item.line ? `:${item.line}` : ""}
              </button>
            </TableCell>
            <TableCell className="tabular-nums">{item.distance}</TableCell>
            <TableCell className="text-xs text-muted-foreground">{item.via.join(", ")}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ImpactResult({
  repositoryId,
  versionId,
  path,
  openFile,
}: {
  repositoryId: string;
  versionId: string;
  path: string;
  openFile: RepositoryTabProps["openFile"];
}) {
  const impact = useQuery({
    queryKey: repositoryKeys.impact(repositoryId, versionId, path),
    queryFn: () => repositoriesApi.impact(repositoryId, { path }),
  });
  if (impact.isPending)
    return <Skeleton className="h-64" role="status" aria-label="Loading impact" />;
  if (impact.isError)
    return <ErrorState error={impact.error} onRetry={() => void impact.refetch()} />;
  const data = impact.data;
  return (
    <div className="grid gap-4" data-testid="impact-result">
      <p className="text-sm">
        Impact of <span className="font-mono">{data.target.path}</span> up to {data.depth} hops:{" "}
        <strong>{data.static.length}</strong> static and <strong>{data.inferred.length}</strong>{" "}
        inferred dependents across {data.files.length} files.
      </p>
      {data.truncated && (
        <p className="flex items-center gap-2 text-sm text-warning" role="status">
          <TriangleAlertIcon className="size-4" /> The result was truncated.
        </p>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Static dependents</CardTitle>
            <CardDescription>
              Reached through relationships resolved from syntax only.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <ItemsTable
              items={data.static}
              label="Static dependents"
              openFile={openFile}
              empty="Nothing depends on this file through static relationships."
            />
          </CardContent>
        </Card>
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Inferred dependents</CardTitle>
            <CardDescription>
              Reached through at least one name-based guess; verify before relying on them.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <ItemsTable
              items={data.inferred}
              label="Inferred dependents"
              openFile={openFile}
              empty="No inferred dependents."
            />
          </CardContent>
        </Card>
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Affected tests</CardTitle>
            <CardDescription>
              Tests that reach this file (test relationships are inferred).
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <ItemsTable
              items={data.tests}
              label="Affected tests"
              openFile={openFile}
              empty="No tests were found that reach this file."
            />
          </CardContent>
        </Card>
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Affected endpoints</CardTitle>
            <CardDescription>API endpoints whose handlers depend on this file.</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <ItemsTable
              items={data.endpoints}
              label="Affected endpoints"
              openFile={openFile}
              empty="No endpoints depend on this file."
            />
          </CardContent>
        </Card>
      </div>
      {data.files.length > 0 && (
        <section aria-label="Affected files" className="space-y-1">
          <h3 className="text-sm font-medium">Affected files</h3>
          <ul className="flex flex-wrap gap-1.5">
            {data.files.map((file) => (
              <li key={file}>
                <button
                  type="button"
                  className="rounded border px-1.5 py-0.5 font-mono text-xs hover:bg-muted"
                  onClick={() => openFile(file)}
                >
                  {file}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

export function ImpactTab({
  repository,
  version,
  params,
  openFile,
  openImpact,
}: RepositoryTabProps) {
  const inputId = useId();
  const listId = useId();
  const current = params.get("impact") ?? "";
  const [value, setValue] = useState(current);
  const [lastCurrent, setLastCurrent] = useState(current);
  if (current !== lastCurrent) {
    setLastCurrent(current);
    setValue(current);
  }
  const tree = useQuery({
    queryKey: repositoryKeys.tree(repository.id, version.id),
    queryFn: () => repositoriesApi.tree(repository.id),
  });
  const analyzable = (tree.data?.files ?? []).filter((file) => file.language !== null);
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const path = value.trim();
    if (!path) {
      setError("Choose a file.");
      return;
    }
    if (tree.data && !tree.data.files.some((file) => file.path === path)) {
      setError("This file is not in the analyzed snapshot.");
      return;
    }
    setError(null);
    openImpact(path);
  }

  return (
    <div className="grid gap-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2" noValidate>
        <div className="grid min-w-72 flex-1 gap-1.5">
          <Label htmlFor={inputId}>File</Label>
          <Input
            id={inputId}
            list={listId}
            placeholder="accounts/services.py"
            value={value}
            aria-invalid={Boolean(error)}
            onChange={(event) => setValue(event.target.value)}
            className="font-mono"
          />
          <datalist id={listId}>
            {analyzable.map((file) => (
              <option key={file.path} value={file.path} />
            ))}
          </datalist>
          {error && <p className="text-xs text-destructive">{error}</p>}
        </div>
        <Button type="submit">
          <RadarIcon /> Analyze impact
        </Button>
      </form>
      {current ? (
        <ImpactResult
          key={current}
          repositoryId={repository.id}
          versionId={version.id}
          path={current}
          openFile={openFile}
        />
      ) : (
        <EmptyState
          icon={RadarIcon}
          title="Pick a file"
          description="See what depends on it — verified static dependents separately from inferred ones — and which tests and endpoints are affected."
        />
      )}
    </div>
  );
}
