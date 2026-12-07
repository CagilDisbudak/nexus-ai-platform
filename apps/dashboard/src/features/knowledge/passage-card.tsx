import { FileTextIcon } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatScore, scoreEntries } from "@/features/knowledge/retrieval";
import type { Citation, PassageScores } from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

function clip(text: string, limit: number, expanded: boolean): string {
  return expanded || text.length <= limit ? text : `${text.slice(0, limit).trimEnd()} …`;
}

/** The scores behind a passage's rank, one chip per source (dense, BM25, RRF, rerank, graph). */
export function ScoreBreakdown({ scores }: { scores: PassageScores | undefined }) {
  const entries = scoreEntries(scores);
  if (entries.length === 0) return null;
  return (
    <ul aria-label="Score breakdown" className="flex flex-wrap gap-1">
      {entries.map((entry) => (
        <li key={entry.key}>
          <Badge variant="secondary" className="font-normal tabular-nums" title={entry.hint}>
            {entry.label} {formatScore(entry.value)}
          </Badge>
        </li>
      ))}
    </ul>
  );
}

/**
 * One retrieved passage with its document, location, score, and (for parent-child chunking) the child
 * chunk that matched inside it. Long passages are clipped until expanded.
 */
export function PassageCard({
  citation,
  highlighted = false,
  register,
  preview = 320,
  testId,
  showScores = false,
}: {
  citation: Citation;
  highlighted?: boolean;
  register?: (element: HTMLElement | null) => void;
  /** Characters shown before "Show the whole passage". */
  preview?: number;
  testId?: string;
  /** Show the per-source score breakdown. */
  showScores?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const matched =
    citation.matched_passage && citation.matched_passage !== citation.passage
      ? citation.matched_passage
      : null;
  const long = citation.passage.length > preview;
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
      data-testid={testId ?? `citation-${citation.number}`}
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
        <Badge variant="outline" title="The score this passage was ranked by">
          score {formatScore(citation.score)}
        </Badge>
      </div>
      {showScores && <ScoreBreakdown scores={citation.scores} />}
      {matched && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-primary">Matched child passage</p>
          <blockquote
            className="border-l-2 border-primary pl-3 leading-relaxed whitespace-pre-wrap"
            data-testid="matched-passage"
          >
            {clip(matched, preview, expanded)}
          </blockquote>
          <p className="pt-1 text-xs font-medium text-muted-foreground">Parent passage</p>
        </div>
      )}
      <blockquote className="border-l-2 pl-3 leading-relaxed whitespace-pre-wrap text-muted-foreground">
        {clip(citation.passage, preview, expanded)}
      </blockquote>
      {(long || (matched !== null && matched.length > preview)) && (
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
