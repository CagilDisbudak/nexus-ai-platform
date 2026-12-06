import { useMutation } from "@tanstack/react-query";
import { FlaskConicalIcon, SearchCodeIcon } from "lucide-react";
import { type FormEvent, useId, useState } from "react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import type { RepositoryTabProps } from "@/features/repositories/tab-props";
import { repositoriesApi } from "@/lib/api/repositories";

export function SearchTab({ repository, openFile }: RepositoryTabProps) {
  const inputId = useId();
  const topKId = useId();
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState("10");
  const [error, setError] = useState<string | null>(null);
  const search = useMutation({
    mutationFn: (body: { query: string; top_k: number }) =>
      repositoriesApi.search(repository.id, body),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = query.trim();
    if (!text) {
      setError("Describe what you are looking for.");
      return;
    }
    setError(null);
    search.mutate({ query: text, top_k: Number(topK) });
  }

  const result = search.data;
  return (
    <div className="grid gap-4">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2" noValidate>
        <div className="grid min-w-72 flex-1 gap-1.5">
          <Label htmlFor={inputId}>Search code</Label>
          <Input
            id={inputId}
            maxLength={2000}
            placeholder="Where is the daily limit checked?"
            value={query}
            aria-invalid={Boolean(error)}
            onChange={(event) => setQuery(event.target.value)}
          />
          {error && <p className="text-xs text-destructive">{error}</p>}
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor={topKId}>Results</Label>
          <Select value={topK} onValueChange={setTopK}>
            <SelectTrigger id={topKId} className="w-24">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {["5", "10", "20", "50"].map((value) => (
                <SelectItem key={value} value={value}>
                  {value}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <Button type="submit" disabled={search.isPending}>
          <SearchCodeIcon /> {search.isPending ? "Searching…" : "Search"}
        </Button>
      </form>

      {search.isPending ? (
        <div className="space-y-2" role="status" aria-label="Searching">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      ) : search.isError ? (
        <ErrorState error={search.error} onRetry={() => search.reset()} />
      ) : !result ? (
        <EmptyState
          icon={SearchCodeIcon}
          title="Semantic code search"
          description="Describe behavior in your own words; results are symbols and small files ranked by meaning, each opening at its exact lines."
        />
      ) : result.results.length === 0 ? (
        <EmptyState
          icon={SearchCodeIcon}
          title="No matches"
          description="Nothing scored above the relevance threshold. Try other words."
        />
      ) : (
        <section aria-label="Search results" className="grid gap-2">
          <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            {result.results.length} results for “{result.query}”
            {result.embedding_model && <span className="font-mono">{result.embedding_model}</span>}
            {result.embedding_simulated && (
              <Badge
                variant="warning"
                title="The deterministic test embedder matches wording, not meaning."
              >
                <FlaskConicalIcon /> Simulated embeddings
              </Badge>
            )}
          </p>
          <ol className="grid gap-2">
            {result.results.map((hit, index) => (
              <li
                key={`${hit.path}:${hit.start_line}:${index}`}
                className="rounded-md border"
                data-testid="search-result"
              >
                <button
                  type="button"
                  onClick={() => openFile(hit.path, hit.start_line, hit.end_line)}
                  className="flex w-full flex-wrap items-center gap-2 border-b px-3 py-2 text-left hover:bg-muted"
                >
                  <span className="font-mono text-xs font-medium">
                    {hit.path}:{hit.start_line}–{hit.end_line}
                  </span>
                  {hit.symbol ? (
                    <>
                      <Badge variant="outline">{hit.symbol.kind}</Badge>
                      <span className="truncate font-mono text-xs">
                        {hit.symbol.qualified_name}
                      </span>
                    </>
                  ) : (
                    <Badge variant="secondary">file</Badge>
                  )}
                  <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                    score {hit.score.toFixed(3)}
                  </span>
                </button>
                <pre className="max-h-48 overflow-auto px-3 py-2 font-mono text-[11px] whitespace-pre-wrap text-muted-foreground">
                  {hit.snippet}
                </pre>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
