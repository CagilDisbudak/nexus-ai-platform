"""Language detection, file roles, and Tree-sitter parsing (CODE-001).

Grammars are loaded once per process. Files with syntax errors are still analyzed: Tree-sitter returns a
partial tree with ERROR nodes, the extractors use whatever parsed, and the file is reported as ``partial``
with its error count.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import PurePosixPath

import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Parser

from nexus_knowledge.code import java_lang, javascript_lang, python_lang
from nexus_knowledge.code.drafts import FileAnalysis, count_errors

LANGUAGES = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
}
_MANIFEST = re.compile(
    r"(^|/)(requirements[^/]*\.txt|requirements/[^/]+\.txt|pyproject\.toml|package\.json|pom\.xml|"
    r"build\.gradle(\.kts)?)$"
)
_CONFIG_SUFFIXES = {".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".properties", ".json", ".xml",
                    ".env.example", ".editorconfig"}  # fmt: skip
_CONFIG_NAMES = {"dockerfile", "makefile", "settings.py", "procfile", ".gitignore", ".dockerignore",
                 "tsconfig.json", "jest.config.js", "babel.config.js", "setup.cfg", "tox.ini",
                 "pytest.ini", ".env.example", "application.properties", "application.yml"}  # fmt: skip
_DOC_SUFFIXES = {".md", ".rst", ".txt", ".adoc"}


def language_for(path: str) -> str | None:
    return LANGUAGES.get(PurePosixPath(path).suffix.lower())


def is_manifest(path: str) -> bool:
    return bool(_MANIFEST.search(path))


def is_test_path(path: str, language: str | None) -> bool:
    if language == "python":
        return python_lang.is_test_file(path)
    if language in {"javascript", "typescript"}:
        return javascript_lang.is_test_file(path)
    if language == "java":
        return java_lang.is_test_file(path)
    return False


def file_role(path: str, language: str | None) -> str:
    name = PurePosixPath(path).name.lower()
    if is_manifest(path):
        return "manifest"
    if is_test_path(path, language):
        return "test"
    if (
        name in _CONFIG_NAMES
        or name.startswith("docker-compose")
        or any(name.endswith(suffix) for suffix in _CONFIG_SUFFIXES)
    ):
        return "config"
    if language is not None:
        return "source"
    if PurePosixPath(name).suffix in _DOC_SUFFIXES or name.startswith(("readme", "license")):
        return "docs"
    return "other"


@lru_cache(maxsize=8)
def _parser(grammar: str) -> Parser:
    capsule = {
        "python": tree_sitter_python.language,
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
        "java": tree_sitter_java.language,
    }[grammar]()
    return Parser(Language(capsule))


def analyze(path: str, source: bytes) -> FileAnalysis | None:
    """Parse one file with its grammar; None for files without a supported language."""
    language = language_for(path)
    if language is None:
        return None
    grammar = "tsx" if path.lower().endswith(".tsx") else language
    tree = _parser(grammar).parse(source)
    root = tree.root_node
    if language == "python":
        analysis = python_lang.extract(path, root)
    elif language == "java":
        analysis = java_lang.extract(path, root)
    else:
        analysis = javascript_lang.extract(path, language, root)
    analysis.error_count = count_errors(root)
    return analysis
