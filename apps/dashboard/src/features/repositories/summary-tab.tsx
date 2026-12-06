import { useQuery } from "@tanstack/react-query";
import { InfoIcon } from "lucide-react";
import type * as React from "react";

import { ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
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
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { formatCount } from "./format";

const COUNT_LABELS: Record<string, string> = {
  files: "Files",
  source_files: "Source files",
  test_files: "Test files",
  lines: "Lines",
  dependencies: "Dependencies",
  unresolved_calls: "Unresolved calls",
  search_chunks: "Search chunks",
};

function Section({
  title,
  description,
  count,
  children,
  flush = false,
}: {
  title: string;
  description?: string;
  count?: number;
  children: React.ReactNode;
  flush?: boolean;
}) {
  return (
    <Card className="overflow-hidden" aria-label={title} role="region">
      <CardHeader>
        <CardTitle>
          {title}
          {count !== undefined && (
            <span className="ml-1.5 text-sm font-normal text-muted-foreground">({count})</span>
          )}
        </CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className={flush ? "p-0" : undefined}>{children}</CardContent>
    </Card>
  );
}

function Location({
  path,
  line,
  openFile,
}: {
  path: string;
  line?: number;
  openFile: RepositoryTabProps["openFile"];
}) {
  return (
    <button
      type="button"
      className="font-mono text-xs underline-offset-2 hover:underline"
      onClick={() => openFile(path, line ?? null)}
    >
      {path}
      {line ? `:${line}` : ""}
    </button>
  );
}

function None({ children }: { children: React.ReactNode }) {
  return <p className="px-6 pb-4 text-sm text-muted-foreground">{children}</p>;
}

export function SummaryTab({ repository, version, openFile }: RepositoryTabProps) {
  const summary = useQuery({
    queryKey: repositoryKeys.summary(repository.id, version.id),
    queryFn: () => repositoriesApi.summary(repository.id),
  });
  if (summary.isPending)
    return (
      <div className="grid gap-4 md:grid-cols-2" role="status" aria-label="Loading">
        <Skeleton className="h-48" />
        <Skeleton className="h-48" />
      </div>
    );
  if (summary.isError)
    return <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />;
  const data = summary.data;
  const totals = Object.entries(data.counts).filter(
    (entry): entry is [string, number] => typeof entry[1] === "number",
  );
  const symbolCounts = data.counts.symbols;
  const edgeCounts = data.counts.edges;

  return (
    <div className="grid gap-4" data-testid="repository-summary">
      <p className="text-xs text-muted-foreground">
        Version {data.version_number}
        {data.commit_sha && (
          <>
            {" "}
            · commit <span className="font-mono">{data.commit_sha.slice(0, 12)}</span>
          </>
        )}
        {data.content_hash && (
          <>
            {" "}
            · content <span className="font-mono">{data.content_hash.slice(0, 12)}</span>
          </>
        )}
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Languages" flush>
          {data.languages.length === 0 ? (
            <None>No analyzed languages.</None>
          ) : (
            <Table aria-label="Languages">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Language</TableHead>
                  <TableHead className="text-right">Files</TableHead>
                  <TableHead className="text-right">Lines</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.languages.map((language) => (
                  <TableRow key={language.language}>
                    <TableCell>{language.language}</TableCell>
                    <TableCell className="text-right tabular-nums">{language.files}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {language.lines.toLocaleString("en")}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Section>
        <Section title="Counts">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
            {totals.map(([key, value]) => (
              <div key={key}>
                <dt className="text-xs text-muted-foreground">{COUNT_LABELS[key] ?? key}</dt>
                <dd className="tabular-nums">{value.toLocaleString("en")}</dd>
              </div>
            ))}
          </dl>
          {[
            ["Symbols", symbolCounts],
            ["Relationships", edgeCounts],
          ].map(([label, values]) =>
            values && typeof values === "object" ? (
              <div key={label as string} className="mt-3 space-y-1">
                <h4 className="text-xs text-muted-foreground">{label as string}</h4>
                <div className="flex flex-wrap gap-1">
                  {Object.entries(values).map(([kind, count]) => (
                    <Badge key={kind} variant="secondary">
                      {kind} {formatCount(count)}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null,
          )}
        </Section>
      </div>

      <Section title="API endpoints" count={data.endpoints.length} flush>
        {data.endpoints.length === 0 ? (
          <None>No endpoints of a supported framework were found.</None>
        ) : (
          <Table aria-label="API endpoints">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Method</TableHead>
                <TableHead>Route</TableHead>
                <TableHead>Handler</TableHead>
                <TableHead>Framework</TableHead>
                <TableHead>Location</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.endpoints.map((endpoint) => (
                <TableRow key={endpoint.symbol_id}>
                  <TableCell>
                    <Badge variant="outline" className="font-mono">
                      {endpoint.method}
                    </Badge>
                  </TableCell>
                  <TableCell className="font-mono text-xs">{endpoint.route}</TableCell>
                  <TableCell className="font-mono text-xs">{endpoint.handler ?? "—"}</TableCell>
                  <TableCell className="text-xs">{endpoint.framework}</TableCell>
                  <TableCell>
                    <Location path={endpoint.path} line={endpoint.line} openFile={openFile} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Database models" count={data.models.length} flush>
          {data.models.length === 0 ? (
            <None>No models of a supported ORM were found.</None>
          ) : (
            <Table aria-label="Database models">
              <TableBody>
                {data.models.map((model) => (
                  <TableRow key={model.symbol_id}>
                    <TableCell className="font-mono text-xs">{model.qualified_name}</TableCell>
                    <TableCell className="text-xs">{model.framework ?? "—"}</TableCell>
                    <TableCell>
                      <Location path={model.path} line={model.line} openFile={openFile} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Section>
        <Section
          title="Tests"
          description={`${data.tests.count} test cases in ${data.tests.files.length} files.`}
        >
          {data.tests.files.length === 0 ? (
            <p className="text-sm text-muted-foreground">No test files were found.</p>
          ) : (
            <ul className="max-h-60 space-y-0.5 overflow-auto">
              {data.tests.files.map((file) => (
                <li key={file}>
                  <Location path={file} openFile={openFile} />
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <Section title="Dependencies" count={data.dependencies.length} flush>
        {data.dependencies.length === 0 ? (
          <None>No dependency manifests (pip, pyproject, npm, Maven, Gradle) were found.</None>
        ) : (
          <Table aria-label="Dependencies">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Name</TableHead>
                <TableHead>Version</TableHead>
                <TableHead>Scope</TableHead>
                <TableHead>Ecosystem</TableHead>
                <TableHead>Manifest</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.dependencies.map((dependency) => (
                <TableRow key={`${dependency.manifest}:${dependency.name}:${dependency.scope}`}>
                  <TableCell className="font-mono text-xs">{dependency.name}</TableCell>
                  <TableCell className="font-mono text-xs">
                    {dependency.version_spec || "—"}
                  </TableCell>
                  <TableCell className="text-xs">{dependency.scope}</TableCell>
                  <TableCell className="text-xs">{dependency.ecosystem}</TableCell>
                  <TableCell>
                    <Location path={dependency.manifest} openFile={openFile} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="Entry points" count={data.entry_points.length}>
          {data.entry_points.length === 0 ? (
            <p className="text-sm text-muted-foreground">No entry points were detected.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {data.entry_points.map((entry) => (
                <li
                  key={`${entry.path}:${entry.line}:${entry.kind}`}
                  className="flex flex-wrap gap-2"
                >
                  <Badge variant="outline">{entry.kind}</Badge>
                  <Location path={entry.path} line={entry.line} openFile={openFile} />
                  <span className="text-xs text-muted-foreground">{entry.detail}</span>
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="Configuration files" count={data.configuration_files.length}>
          {data.configuration_files.length === 0 ? (
            <p className="text-sm text-muted-foreground">None.</p>
          ) : (
            <ul className="max-h-60 space-y-0.5 overflow-auto">
              {data.configuration_files.map((file) => (
                <li key={file}>
                  <Location path={file} openFile={openFile} />
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <Section
        title="Dead-code candidates"
        count={data.dead_code_candidates.length}
        description="Candidates only: symbols without static references. Frameworks, reflection, and external callers are invisible to static analysis, so check each one before removing it."
        flush
      >
        {data.dead_code_candidates.length === 0 ? (
          <None>No candidates.</None>
        ) : (
          <Table aria-label="Dead-code candidates">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Symbol</TableHead>
                <TableHead>Reason</TableHead>
                <TableHead>Inferred references</TableHead>
                <TableHead>Location</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.dead_code_candidates.map((candidate) => (
                <TableRow key={candidate.symbol_id}>
                  <TableCell>
                    <Badge variant="outline" className="mr-1.5">
                      {candidate.kind}
                    </Badge>
                    <span className="font-mono text-xs">{candidate.qualified_name}</span>
                  </TableCell>
                  <TableCell className="text-xs">{candidate.reason}</TableCell>
                  <TableCell className="tabular-nums">{candidate.inferred_references}</TableCell>
                  <TableCell>
                    <Location path={candidate.path} line={candidate.line} openFile={openFile} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>

      {(data.parse_errors.length > 0 || Object.keys(data.skipped_files).length > 0) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {data.parse_errors.length > 0 && (
            <Section title="Parse errors" count={data.parse_errors.length}>
              <ul className="space-y-0.5 text-sm">
                {data.parse_errors.map((error) => (
                  <li key={error.path} className="flex gap-2">
                    <Location path={error.path} openFile={openFile} />
                    <span className="text-xs text-muted-foreground">
                      {error.status} · {error.errors} errors
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}
          {Object.keys(data.skipped_files).length > 0 && (
            <Section title="Skipped files" description="Left out of the snapshot, by reason.">
              <dl className="grid grid-cols-2 gap-2 text-sm">
                {Object.entries(data.skipped_files).map(([reason, count]) => (
                  <div key={reason}>
                    <dt className="text-xs text-muted-foreground">{reason.replaceAll("_", " ")}</dt>
                    <dd className="tabular-nums">{count}</dd>
                  </div>
                ))}
              </dl>
            </Section>
          )}
        </div>
      )}

      <Section title="Analysis limitations" description="As reported by the analyzer.">
        <ul className="space-y-1.5 text-sm" aria-label="Analysis limitations">
          {data.limitations.map((limitation) => (
            <li key={limitation} className="flex gap-2">
              <InfoIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
              <span>{limitation}</span>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
