import { lazy, Suspense } from "react";

import type { CodeViewerProps, DiffViewerProps } from "@/components/code/monaco-editors";
import { Skeleton } from "@/components/ui/skeleton";

// Monaco is several megabytes: it loads on first use, in its own chunks, never with the main bundle.
const LazyCodeViewer = lazy(() =>
  import("@/components/code/monaco-editors").then((module) => ({ default: module.CodeViewer })),
);
const LazyDiffViewer = lazy(() =>
  import("@/components/code/monaco-editors").then((module) => ({ default: module.DiffViewer })),
);

function EditorFallback({ height }: { height: number | string }) {
  return (
    <div role="status" aria-label="Loading editor" style={{ height }}>
      <Skeleton className="h-full w-full" />
    </div>
  );
}

/** Read-only code viewer (Monaco, loaded lazily). */
export function CodeViewer(props: CodeViewerProps) {
  return (
    <Suspense fallback={<EditorFallback height={props.height ?? 520} />}>
      <LazyCodeViewer {...props} />
    </Suspense>
  );
}

/** Side-by-side or inline diff viewer (Monaco, loaded lazily). */
export function DiffViewer(props: DiffViewerProps) {
  return (
    <Suspense fallback={<EditorFallback height={props.height ?? 520} />}>
      <LazyDiffViewer {...props} />
    </Suspense>
  );
}
