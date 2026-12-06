import {
  BotIcon,
  ChevronDownIcon,
  FileTextIcon,
  QuoteIcon,
  SearchXIcon,
  TriangleAlertIcon,
} from "lucide-react";
import { useRef, useState } from "react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { answerSegments } from "@/features/knowledge/labels";
import { CostBasisBadge, SimulatedBadge } from "@/features/models/gateway-badges";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import type { CostBasis } from "@/lib/api/gateway";
import type { Citation, QueryResponse } from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

const PASSAGE_PREVIEW = 320;

function CitationCard({
  citation,
  highlighted,
  register,
}: {
  citation: Citation;
  highlighted: boolean;
  register?: (element: HTMLElement | null) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const long = citation.passage.length > PASSAGE_PREVIEW;
  const shown =
    expanded || !long
      ? citation.passage
      : `${citation.passage.slice(0, PASSAGE_PREVIEW).trimEnd()} …`;
  const location = [
    citation.section,
    citation.page !== null ? `page ${citation.page}` : null,
    `version ${citation.version_number}`,
  ].filter(Boolean);
  return (
    <li
      ref={register}
      tabIndex={-1}
      aria-label={`Source ${citation.number}: ${citation.document_title}`}
      className={cn(
        "space-y-2 rounded-lg border p-3 text-sm transition-colors outline-none",
        highlighted && "border-primary bg-primary/5 ring-2 ring-primary/40",
      )}
      data-testid={`citation-${citation.number}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary/10 font-mono text-xs text-primary">
            {citation.number}
          </span>
          <div className="min-w-0">
            <p className="font-medium break-words">{citation.document_title}</p>
            <p className="flex flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground">
              <FileTextIcon className="size-3" />
              <span className="break-all">{citation.filename}</span>
              {location.map((part) => (
                <span key={part}>· {part}</span>
              ))}
            </p>
          </div>
        </div>
        <Badge variant="outline" title="Cosine similarity between the question and this passage">
          score {citation.score.toFixed(3)}
        </Badge>
      </div>
      <blockquote className="border-l-2 pl-3 leading-relaxed whitespace-pre-wrap text-muted-foreground">
        {shown}
      </blockquote>
      {long && (
        <Button
          variant="ghost"
          size="sm"
          className="h-7 px-2 text-xs"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? "Show less" : "Show the whole passage"}
        </Button>
      )}
    </li>
  );
}

/** A grounded answer: inline `[n]` markers jump to their citation; all retrieved passages stay visible. */
export function AnswerView({ result }: { result: QueryResponse }) {
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const [showSources, setShowSources] = useState(result.status === "insufficient_evidence");
  const cards = useRef(new Map<number, HTMLElement>());
  const known = new Set(result.citations.map((citation) => citation.number));

  function focusCitation(number: number) {
    setHighlighted(number);
    const element = cards.current.get(number);
    element?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    element?.focus({ preventScroll: true });
  }

  const insufficient = result.status === "insufficient_evidence";
  return (
    <article aria-label="Knowledge answer" className="space-y-4">
      <header className="flex flex-wrap items-center gap-2 text-xs">
        <span className="flex size-6 items-center justify-center rounded-md bg-primary/10">
          <BotIcon className="size-3.5 text-primary" />
        </span>
        {result.mode === "extractive" ? (
          <Badge variant="secondary">
            <QuoteIcon /> Extractive · no model
          </Badge>
        ) : (
          <span className="font-mono font-medium">{result.model?.alias ?? "Gateway"}</span>
        )}
        {result.model?.simulated && <SimulatedBadge prominent />}
        {result.retrieval.embedding_simulated && (
          <Badge variant="warning">Simulated embeddings</Badge>
        )}
      </header>

      {insufficient ? (
        <Alert variant="warning" role="status">
          <SearchXIcon />
          <div>
            <p className="font-medium">Not enough evidence to answer</p>
            <p className="text-muted-foreground">
              The selected knowledge bases contain no passage that supports an answer, so none is
              given rather than a guess.
            </p>
          </div>
        </Alert>
      ) : (
        result.answer && (
          <div
            className="text-sm leading-relaxed break-words whitespace-pre-wrap"
            data-testid="knowledge-answer"
          >
            {answerSegments(result.answer, known).map((segment, index) =>
              segment.kind === "text" ? (
                <span key={index}>{segment.text}</span>
              ) : (
                <button
                  key={index}
                  type="button"
                  onClick={() => focusCitation(segment.number)}
                  aria-label={`Source ${segment.number}`}
                  className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary/10 px-1 align-text-top font-mono text-[11px] text-primary hover:bg-primary/20 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {segment.number}
                </button>
              ),
            )}
          </div>
        )
      )}

      {result.warnings.length > 0 && (
        <ul aria-label="Warnings" className="space-y-1 text-xs text-muted-foreground">
          {result.warnings.map((warning) => (
            <li key={warning} className="flex items-start gap-1.5">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-warning" />
              {warning}
            </li>
          ))}
        </ul>
      )}

      <dl className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted-foreground">
        <div className="flex gap-1.5">
          <dt>Passages</dt>
          <dd className="text-foreground tabular-nums">{result.retrieval.passages}</dd>
        </div>
        {result.usage && (
          <>
            <div className="flex gap-1.5">
              <dt>Tokens</dt>
              <dd className="text-foreground tabular-nums">
                {formatTokens(result.usage.prompt_tokens)} in ·{" "}
                {formatTokens(result.usage.completion_tokens)} out
              </dd>
            </div>
            <div className="flex items-center gap-1.5">
              <dt>Cost</dt>
              <dd className="flex items-center gap-1.5 text-foreground tabular-nums">
                {formatUsd(result.usage.cost_usd)}
                <CostBasisBadge basis={result.usage.cost_basis as CostBasis} />
              </dd>
            </div>
          </>
        )}
        <div className="flex gap-1.5">
          <dt>Retrieval</dt>
          <dd className="text-foreground tabular-nums">{formatMs(result.retrieval.latency_ms)}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt>Total</dt>
          <dd className="text-foreground tabular-nums">{formatMs(result.latency_ms)}</dd>
        </div>
      </dl>

      {result.citations.length > 0 && (
        <section aria-label="Citations" className="space-y-2">
          <h3 className="text-sm font-medium">Citations</h3>
          <ol className="space-y-2">
            {result.citations.map((citation) => (
              <CitationCard
                key={citation.number}
                citation={citation}
                highlighted={highlighted === citation.number}
                register={(element) => {
                  if (element) cards.current.set(citation.number, element);
                  else cards.current.delete(citation.number);
                }}
              />
            ))}
          </ol>
        </section>
      )}

      {result.sources.length > 0 && (
        <section aria-label="Retrieved passages" className="space-y-2">
          <Button
            variant="ghost"
            size="sm"
            className="-ml-2"
            aria-expanded={showSources}
            onClick={() => setShowSources((value) => !value)}
          >
            <ChevronDownIcon className={cn("transition-transform", showSources && "rotate-180")} />
            All retrieved passages ({result.sources.length})
          </Button>
          {showSources && (
            <ol className="space-y-2">
              {result.sources.map((source) => (
                <CitationCard key={source.chunk_id} citation={source} highlighted={false} />
              ))}
            </ol>
          )}
        </section>
      )}
    </article>
  );
}
