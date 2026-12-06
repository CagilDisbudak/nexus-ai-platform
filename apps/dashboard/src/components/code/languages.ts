/** Language detection for the read-only code viewer (Monaco language ids registered in monaco-setup). */

const BY_EXTENSION: Record<string, string> = {
  py: "python",
  pyi: "python",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  jsx: "javascript",
  // No JSON language service is bundled; the JavaScript grammar highlights JSON well.
  json: "javascript",
  ts: "typescript",
  mts: "typescript",
  cts: "typescript",
  tsx: "typescript",
  java: "java",
  md: "markdown",
  markdown: "markdown",
  yml: "yaml",
  yaml: "yaml",
  ini: "ini",
  cfg: "ini",
  toml: "ini",
  conf: "ini",
  properties: "ini",
  xml: "xml",
  svg: "xml",
  html: "html",
  htm: "html",
  css: "css",
  sh: "shell",
  bash: "shell",
  sql: "sql",
};

const BY_NAME: Record<string, string> = {
  dockerfile: "dockerfile",
  ".env.example": "ini",
  ".editorconfig": "ini",
  ".gitignore": "ini",
};

/** Knowledge engine language names (Tree-sitter grammars) to Monaco language ids. */
const BY_ANALYZED_LANGUAGE: Record<string, string> = {
  python: "python",
  javascript: "javascript",
  typescript: "typescript",
  java: "java",
};

export function monacoLanguage(path: string, analyzed?: string | null): string {
  if (analyzed && BY_ANALYZED_LANGUAGE[analyzed]) return BY_ANALYZED_LANGUAGE[analyzed];
  const name = path.split("/").pop()?.toLowerCase() ?? "";
  if (BY_NAME[name]) return BY_NAME[name];
  if (name.startsWith("dockerfile")) return "dockerfile";
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "plaintext";
  return BY_EXTENSION[name.slice(dot + 1)] ?? "plaintext";
}

const LABELS: Record<string, string> = {
  python: "Python",
  javascript: "JavaScript",
  typescript: "TypeScript",
  java: "Java",
  markdown: "Markdown",
  yaml: "YAML",
  ini: "INI / TOML",
  xml: "XML",
  html: "HTML",
  css: "CSS",
  shell: "Shell",
  sql: "SQL",
  dockerfile: "Dockerfile",
  plaintext: "Plain text",
};

export function languageLabel(language: string | null | undefined): string {
  if (!language) return "Plain text";
  return LABELS[language] ?? language.charAt(0).toUpperCase() + language.slice(1);
}
