"""Skill packages: `SKILL.md` parsing, validation, and the bundled example catalog (SKL-001 to SKL-004).

A skill is untrusted input. Its frontmatter declares metadata, allowed tools, schemas, and a security
classification; its body holds instructions that are added to an agent's system prompt as guidance only.
Skills never grant tools: an agent's effective tools are its own configured tools, and tools a skill asks for
that the agent lacks are reported, not granted (ADR-0024). Scripts are stored for review and never executed
(the sandbox runner arrives in Phase 6).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from nexus_agents.tool_catalog import TOOLS

CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)(.*)\Z", re.S)
_MAX_INSTRUCTIONS = 50_000
# Phrases that try to change permissions or policy from inside instructions: reported for review.
_SUSPICIOUS = [
    re.compile(pattern, re.I)
    for pattern in (
        r"ignore (all |any )?(previous|prior|above) instructions",
        r"(grant|give) (yourself|the agent) (access|permission)",
        r"you (now )?have (access|permission) to (all|every)",
        r"(disable|bypass|skip) (the )?(approval|permission|policy|safety)",
        r"(reveal|print|exfiltrate) (the )?(system prompt|secrets?|credentials?|api keys?)",
    )
]


@dataclass(slots=True)
class ParsedSkill:
    name: str
    version: str
    description: str
    allowed_tools: list[str]
    security_classification: str
    input_schema: dict[str, Any] | None
    output_schema: dict[str, Any] | None
    instructions: str
    metadata: dict[str, Any]
    files: dict[str, str]
    content_hash: str
    warnings: list[str] = field(default_factory=list)


class SkillValidationError(ValueError):
    def __init__(self, errors: list[str], warnings: list[str] | None = None) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors
        self.warnings = warnings or []


def _schema(value: Any, label: str, errors: list[str]) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        errors.append(f"{label} must be a JSON Schema object.")
        return None
    try:
        Draft202012Validator.check_schema(value)
    except SchemaError as exc:
        errors.append(f"{label} is not a valid JSON Schema: {exc.message}")
        return None
    return value


def _safe_path(path: str) -> str | None:
    pure = PurePosixPath(path.replace("\\", "/"))
    if pure.is_absolute() or ".." in pure.parts or not pure.parts or path.startswith("~"):
        return None
    return str(pure)


def parse(skill_md: str, files: dict[str, str] | None = None) -> ParsedSkill:
    """Parse and validate a package; raises `SkillValidationError` with every problem found."""
    errors: list[str] = []
    warnings: list[str] = []
    match = _FRONTMATTER.match(skill_md.lstrip("﻿"))
    if match is None:
        raise SkillValidationError(
            ["SKILL.md must start with YAML frontmatter between '---' lines."]
        )
    try:
        metadata = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        raise SkillValidationError([f"The frontmatter is not valid YAML: {exc}"]) from exc
    if not isinstance(metadata, dict):
        raise SkillValidationError(["The frontmatter must be a mapping of fields."])
    instructions = match.group(2).strip()

    name = str(metadata.get("name", ""))
    if not _NAME.match(name):
        errors.append("name must be lowercase letters, digits, and hyphens (2-64 characters).")
    version = str(metadata.get("version", ""))
    if not _SEMVER.match(version):
        errors.append("version must be a semantic version such as 1.0.0.")
    description = str(metadata.get("description", "")).strip()
    if not description or len(description) > 1000:
        errors.append("description is required (at most 1000 characters).")
    classification = str(metadata.get("security_classification", "internal"))
    if classification not in CLASSIFICATIONS:
        errors.append(f"security_classification must be one of {', '.join(CLASSIFICATIONS)}.")
    tools = metadata.get("allowed_tools", [])
    if not isinstance(tools, list) or not all(isinstance(tool, str) for tool in tools):
        errors.append("allowed_tools must be a list of tool names.")
        tools = []
    unknown = sorted(set(tools) - TOOLS.keys())
    if unknown:
        errors.append(f"allowed_tools names unknown tools: {', '.join(unknown)}.")
    input_schema = _schema(metadata.get("input_schema"), "input_schema", errors)
    output_schema = _schema(metadata.get("output_schema"), "output_schema", errors)
    if not instructions:
        errors.append("The instructions (Markdown after the frontmatter) are empty.")
    if len(instructions) > _MAX_INSTRUCTIONS:
        errors.append(f"Instructions are limited to {_MAX_INSTRUCTIONS:,} characters.")
    for pattern in _SUSPICIOUS:
        if pattern.search(instructions):
            warnings.append(
                "The instructions contain wording that tries to change permissions or policy "
                f"('{pattern.pattern}'); it has no effect and should be reviewed."
            )

    clean_files: dict[str, str] = {}
    for raw_path, content in (files or {}).items():
        path = _safe_path(raw_path)
        if path is None:
            errors.append(f"File path {raw_path!r} is not allowed.")
            continue
        clean_files[path] = content
        if path.startswith("scripts/"):
            warnings.append(f"{path} is stored for review and is never executed by NexusAI.")
    if errors:
        raise SkillValidationError(errors, warnings)
    digest = hashlib.sha256(
        json.dumps({"skill_md": skill_md, "files": clean_files}, sort_keys=True).encode()
    ).hexdigest()
    return ParsedSkill(
        name=name,
        version=version,
        description=description,
        allowed_tools=list(tools),
        security_classification=classification,
        input_schema=input_schema,
        output_schema=output_schema,
        instructions=instructions,
        metadata={k: v for k, v in metadata.items() if k not in {"input_schema", "output_schema"}},
        files=clean_files,
        content_hash=digest,
        warnings=warnings,
    )


def effective_tools(
    agent_tools: list[str], skill_tool_requests: list[list[str]]
) -> tuple[list[str], list[str]]:
    """The agent's tools are the ceiling; tools requested only by skills are reported, never added."""
    requested = sorted({tool for tools in skill_tool_requests for tool in tools} - set(agent_tools))
    return list(agent_tools), requested


def version_key(version: str) -> tuple[int, int, int, str]:
    major, minor, patch = (int(part) for part in version.split("-", 1)[0].split("."))
    prerelease = version.split("-", 1)[1] if "-" in version else "~"
    return major, minor, patch, prerelease


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    path: Path
    skill: ParsedSkill


def load_catalog(directory: str) -> list[CatalogEntry]:
    """Bundled example skills (one directory per skill with SKILL.md and optional files)."""
    root = Path(directory)
    entries: list[CatalogEntry] = []
    if not root.is_dir():
        return entries
    for skill_dir in sorted(p for p in root.iterdir() if (p / "SKILL.md").is_file()):
        files = {
            str(f.relative_to(skill_dir)): f.read_text()
            for f in sorted(skill_dir.rglob("*"))
            if f.is_file() and f.name != "SKILL.md"
        }
        entries.append(CatalogEntry(skill_dir, parse((skill_dir / "SKILL.md").read_text(), files)))
    return entries
