"""Dependency manifests: requirements files, pyproject.toml (PEP 621, Poetry, dependency groups),
package.json, pom.xml, and build.gradle(.kts).

Only declared dependencies are reported (no lockfile resolution, no transitive dependencies). Maven property
references are substituted from the same POM's ``<properties>``; parent POMs and BOMs are not read. Gradle
files are scanned for string and map notations in dependency configurations, not evaluated.
"""

from __future__ import annotations

import json
import re
import tomllib
import xml.etree.ElementTree as ElementTree  # nosec B405 - documents with DOCTYPE/ENTITY are refused first
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")
_GRADLE_STRING = re.compile(
    r"\b(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|testCompileOnly|"
    r"annotationProcessor|kapt|compile|testCompile)\s*\(?\s*[\"']([^\"':]+):([^\"':]+)(?::([^\"']+))?[\"']"
)
_GRADLE_MAP = re.compile(
    r"\b(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly)\s*\(?\s*"
    r"group\s*[:=]\s*[\"']([^\"']+)[\"']\s*,\s*name\s*[:=]\s*[\"']([^\"']+)[\"']"
    r"(?:\s*,\s*version\s*[:=]\s*[\"']([^\"']+)[\"'])?"
)
_PROPERTY = re.compile(r"\$\{([^}]+)\}")
_MAX_SPEC = 300


@dataclass(frozen=True, slots=True)
class DependencyDraft:
    ecosystem: str
    name: str
    version_spec: str
    scope: str
    line: int | None = None


def _pep508(requirement: str, scope: str, line: int | None = None) -> DependencyDraft | None:
    requirement = requirement.split(";", 1)[0].strip()
    match = _REQUIREMENT.match(requirement)
    if not match or requirement.startswith(("-", "git+", "http:", "https:", "file:", ".")):
        return None
    return DependencyDraft(
        "pip", match.group(1).lower(), match.group(3).strip()[:_MAX_SPEC], scope, line
    )


def _requirements(content: str, path: str) -> list[DependencyDraft]:
    name = PurePosixPath(path).name.lower()
    scope = "dev" if any(marker in name for marker in ("dev", "test", "lint")) else "main"
    found = []
    for number, raw in enumerate(content.splitlines(), start=1):
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        dependency = _pep508(line, scope, number)
        if dependency is not None:
            found.append(dependency)
    return found


def _pyproject(content: str) -> list[DependencyDraft]:
    data = tomllib.loads(content)
    found: list[DependencyDraft] = []
    project = data.get("project", {})
    for requirement in project.get("dependencies", []) or []:
        found.extend(d for d in [_pep508(str(requirement), "main")] if d)
    for group, items in (project.get("optional-dependencies", {}) or {}).items():
        found.extend(d for item in items if (d := _pep508(str(item), f"optional:{group}")))
    for group, items in (data.get("dependency-groups", {}) or {}).items():
        found.extend(
            d for item in items if isinstance(item, str) and (d := _pep508(item, f"group:{group}"))
        )
    poetry = data.get("tool", {}).get("poetry", {})
    sections: list[tuple[str, dict[str, Any]]] = [
        ("main", poetry.get("dependencies", {}) or {}),
        ("dev", poetry.get("dev-dependencies", {}) or {}),
    ]
    sections += [
        (f"group:{g}", v.get("dependencies", {}) or {})
        for g, v in (poetry.get("group", {}) or {}).items()
    ]
    for scope, table in sections:
        for name, spec in table.items():
            if name.lower() == "python":
                continue
            version = spec.get("version", "") if isinstance(spec, dict) else str(spec)
            found.append(DependencyDraft("pip", name.lower(), str(version)[:_MAX_SPEC], scope))
    return found


def _package_json(content: str) -> list[DependencyDraft]:
    data = json.loads(content)
    if not isinstance(data, dict):
        return []
    found = []
    for section, scope in (("dependencies", "main"), ("devDependencies", "dev"),
                           ("peerDependencies", "peer"), ("optionalDependencies", "optional")):  # fmt: skip
        for name, spec in (data.get(section) or {}).items():
            found.append(DependencyDraft("npm", str(name), str(spec)[:_MAX_SPEC], scope))
    return found


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _pom(content: str) -> list[DependencyDraft]:
    if "<!DOCTYPE" in content or "<!ENTITY" in content:
        return []  # never let the XML parser expand entities
    root = ElementTree.fromstring(content)  # noqa: S314  # nosec B314 - DOCTYPE/ENTITY refused above
    properties: dict[str, str] = {}
    children = {_local(child.tag): child for child in root}
    if "properties" in children:
        properties = {_local(p.tag): (p.text or "").strip() for p in children["properties"]}
    if "version" in children:
        properties.setdefault("project.version", (children["version"].text or "").strip())

    def value(element: ElementTree.Element, name: str) -> str:
        for child in element:
            if _local(child.tag) == name:
                raw = (child.text or "").strip()
                return _PROPERTY.sub(lambda m: properties.get(m.group(1), m.group(0)), raw)
        return ""

    found = []
    dependencies = children.get("dependencies")
    for dependency in dependencies if dependencies is not None else []:
        group, artifact = value(dependency, "groupId"), value(dependency, "artifactId")
        if group and artifact:
            found.append(
                DependencyDraft(
                    "maven",
                    f"{group}:{artifact}",
                    value(dependency, "version")[:_MAX_SPEC],
                    value(dependency, "scope") or "compile",
                )
            )
    return found


def _gradle(content: str) -> list[DependencyDraft]:
    found = []
    for pattern in (_GRADLE_STRING, _GRADLE_MAP):
        for match in pattern.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            configuration, group, name, version = match.groups()
            found.append(
                DependencyDraft(
                    "gradle", f"{group}:{name}", (version or "")[:_MAX_SPEC], configuration, line
                )
            )
    return found


def parse_manifest(path: str, content: str) -> list[DependencyDraft]:
    """Declared dependencies of a manifest file; malformed manifests yield an empty list."""
    name = PurePosixPath(path).name.lower()
    try:
        if name.endswith(".txt"):
            found = _requirements(content, path)
        elif name == "pyproject.toml":
            found = _pyproject(content)
        elif name == "package.json":
            found = _package_json(content)
        elif name == "pom.xml":
            found = _pom(content)
        elif name.startswith("build.gradle"):
            found = _gradle(content)
        else:
            return []
    except (ValueError, TypeError, AttributeError, ElementTree.ParseError):
        return []
    unique: dict[tuple[str, str, str], DependencyDraft] = {}
    for dependency in found:
        unique.setdefault((dependency.ecosystem, dependency.name, dependency.scope), dependency)
    return list(unique.values())
