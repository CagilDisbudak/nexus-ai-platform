/**
 * Monaco editor, bundled locally (no CDN): the platform is self-hosted and must work offline.
 *
 * Imported only by the lazily loaded editor module, so Monaco stays out of the main bundle. Only the
 * editor core, the features a read-only viewer and the diff editor need, and Monarch tokenizers for
 * common languages are included; language services (TypeScript, JSON, CSS, HTML workers) are left out
 * on purpose, so the editor worker is the only web worker.
 */

import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/editor";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";

import "monaco-editor/features/codeEditor/register";
import "monaco-editor/features/diffEditor/register";
import "monaco-editor/features/codicon/register";
import "monaco-editor/features/find/register";
import "monaco-editor/features/folding/register";
import "monaco-editor/features/bracketMatching/register";
import "monaco-editor/features/wordHighlighter/register";
import "monaco-editor/features/clipboard/register";
import "monaco-editor/features/contextmenu/register";
import "monaco-editor/features/gotoLine/register";
import "monaco-editor/features/readOnlyMessage/register";
import "monaco-editor/features/stickyScroll/register";

// Monarch tokenizers; each registration loads its grammar lazily on first use.
import "monaco-editor/languages/definitions/python/register";
import "monaco-editor/languages/definitions/javascript/register";
import "monaco-editor/languages/definitions/typescript/register";
import "monaco-editor/languages/definitions/java/register";
import "monaco-editor/languages/definitions/markdown/register";
import "monaco-editor/languages/definitions/yaml/register";
import "monaco-editor/languages/definitions/ini/register";
import "monaco-editor/languages/definitions/xml/register";
import "monaco-editor/languages/definitions/html/register";
import "monaco-editor/languages/definitions/css/register";
import "monaco-editor/languages/definitions/shell/register";
import "monaco-editor/languages/definitions/sql/register";
import "monaco-editor/languages/definitions/dockerfile/register";

// The editor worker (diff computation, links) is emitted by Vite as a same-origin module worker, which the
// dashboard's Content-Security-Policy (`script-src 'self'`) allows.
globalThis.MonacoEnvironment = {
  getWorker: () => new EditorWorker(),
};

// @monaco-editor/react uses this instance instead of injecting a loader script from a CDN.
loader.config({ monaco });

export { monaco };
