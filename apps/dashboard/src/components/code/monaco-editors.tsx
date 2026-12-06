/**
 * Read-only Monaco code viewer and diff viewer. This module is loaded lazily (see code-viewer.tsx), so
 * Monaco and its worker are code-split from the rest of the dashboard.
 */

import { DiffEditor, Editor, type OnMount } from "@monaco-editor/react";
import { useEffect, useRef } from "react";

import { monaco } from "@/components/code/monaco-setup";
import { Skeleton } from "@/components/ui/skeleton";
import { useThemeStore } from "@/lib/theme";

type CodeEditor = Parameters<OnMount>[0];

const FONT_FAMILY = "'Geist Mono Variable', ui-monospace, SFMono-Regular, Menlo, monospace";

const SHARED_OPTIONS = {
  readOnly: true,
  domReadOnly: true,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  automaticLayout: true,
  fontFamily: FONT_FAMILY,
  fontSize: 12.5,
  lineHeight: 19,
  renderWhitespace: "selection",
  contextmenu: true,
  wordWrap: "off",
  stickyScroll: { enabled: true },
} as const;

export interface CodeViewerProps {
  content: string;
  /** Monaco language id (see `monacoLanguage`). */
  language: string;
  /** Lines to select and scroll to (1-based, inclusive). */
  line?: number | null;
  endLine?: number | null;
  height?: number | string;
  /** Accessible name of the editor. */
  label: string;
}

function revealLines(editor: CodeEditor, line?: number | null, endLine?: number | null) {
  const model = editor.getModel();
  if (!model || !line) return;
  const first = Math.min(Math.max(line, 1), model.getLineCount());
  const last = Math.min(Math.max(endLine ?? first, first), model.getLineCount());
  editor.setSelection(new monaco.Range(first, 1, last, model.getLineMaxColumn(last)));
  editor.revealLinesInCenter(first, last);
}

export function CodeViewer({
  content,
  language,
  line,
  endLine,
  height = 520,
  label,
}: CodeViewerProps) {
  const theme = useThemeStore((state) => state.theme);
  const editorRef = useRef<CodeEditor | null>(null);

  useEffect(() => {
    if (editorRef.current) revealLines(editorRef.current, line, endLine);
  }, [content, line, endLine]);

  return (
    <div className="overflow-hidden rounded-md border" data-testid="code-viewer">
      <Editor
        height={height}
        value={content}
        language={language}
        theme={theme === "dark" ? "vs-dark" : "vs"}
        loading={<Skeleton className="h-full w-full rounded-none" />}
        options={{ ...SHARED_OPTIONS, ariaLabel: label }}
        onMount={(editor) => {
          editorRef.current = editor;
          revealLines(editor, line, endLine);
        }}
      />
    </div>
  );
}

export interface DiffViewerProps {
  original: string;
  modified: string;
  language: string;
  sideBySide?: boolean;
  height?: number | string;
  label: string;
}

export function DiffViewer({
  original,
  modified,
  language,
  sideBySide = true,
  height = 520,
  label,
}: DiffViewerProps) {
  const theme = useThemeStore((state) => state.theme);
  return (
    <div className="overflow-hidden rounded-md border" data-testid="diff-viewer">
      <DiffEditor
        height={height}
        original={original}
        modified={modified}
        language={language}
        theme={theme === "dark" ? "vs-dark" : "vs"}
        loading={<Skeleton className="h-full w-full rounded-none" />}
        options={{
          ...SHARED_OPTIONS,
          originalEditable: false,
          renderSideBySide: sideBySide,
          ignoreTrimWhitespace: false,
          originalAriaLabel: `${label} (original)`,
          modifiedAriaLabel: `${label} (changed)`,
        }}
      />
    </div>
  );
}
