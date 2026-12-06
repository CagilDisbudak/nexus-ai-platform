# ADR-0024: Skills as versioned instruction packages that cannot grant permissions

- Status: Accepted
- Date: 2026-12-06

## Context

Teams want to reuse proven instructions ("how we analyze incidents", "our REST API checklist") across agents
(SKL-001 to SKL-006). Skills are authored by people who may not be administrators, and may come from shared
catalogs. They must not become a way to give an agent tools or permissions it was not configured with, and
must not run code.

## Decision

- **Package format:** a `SKILL.md` file with YAML frontmatter, plus optional files.
  - Frontmatter fields: `name`, semantic `version`, `description`, `allowed_tools`,
    `security_classification` (public, internal, confidential, or restricted), and optional `input_schema`
    and `output_schema`.
  - The Markdown body holds the instructions. Optional files (`docs/`, `templates/`, `scripts/`) are stored
    for review only.
- **Validation:** YAML is parsed with `safe_load`, and every problem is reported at once. The checks:
  - names follow the slug pattern and versions follow semver;
  - tool names are known and schemas are valid JSON Schema;
  - instructions are not empty and stay under 50,000 characters;
  - file paths stay inside the package (no absolute paths, `..`, or `~`).

  `POST /api/v1/agents/skills/validate` runs the same checks without storing anything.
- **Warnings, not enforcement:** wording that tries to change permissions or policy produces a warning shown
  with the version. Examples: "ignore previous instructions", "grant yourself access", "bypass the approval".
  Files under `scripts/` produce a warning that they are never executed.
- **Versions:** each skill version is immutable and identified by a content hash. A new version must be newer
  than the latest one and keep the skill's name. Agents reference **skill version IDs**, so an agent version
  always runs exactly the skills it was created with. Executions store a snapshot (name, version, hash) for
  tracking.
- **Tool ceiling:** an agent's `tools` are the ceiling.
  - A skill's `allowed_tools` is a request, never a grant. Tools requested by skills but not configured on the
    agent are reported as `effective_tools.requested_by_skills_but_not_granted`.
  - The model is offered only the agent's tools. A call to any other tool is denied and audited.
  - Tool permissions are still checked against the requester's delegation (ADR-0022).
- **Prompting:** skill instructions are added to the system prompt as guidance from an installed skill that
  cannot change tools, permissions, or the rules that follow it.
- **Catalog:** example skills ship in `skills/` (copied into the image at `/opt/nexus/skills`). Installing a
  catalog skill copies it into the workspace as an ordinary skill version. Installing it again is
  idempotent.

## Alternatives

- **Skills that add tools:** convenient, but turns every skill author into a permission administrator.
- **Executing skill scripts:** needs the sandbox (Phase 6) and an approval model. Until then scripts are
  inert.
- **Mutable skills referenced by name:** silent behavior changes in existing agents. Version IDs keep
  executions reproducible.

## Consequences

- Skills change what an agent knows and how it works, never what it may do.
- Updating a skill means creating a new agent version that references the new skill version. This is
  deliberate: every behavior change is a reviewable version.

## Trade-offs

- Suspicious-wording detection is heuristic and English-only. It informs reviewers and does not block.
- Prompt injection inside skill text can still influence the model's wording. It cannot change tools,
  permissions, budgets, or approvals.

## Current implementation status

Implemented in Phase 4: `nexus_agents/skills.py`, `api/registry.py` (skills routes), and `engine.py` (prompt
assembly). Tests cover parsing, validation errors, unsafe paths, warnings, versions, catalog installation,
and acceptance criterion 5: a skill requesting `create_report` neither appears among the offered tools nor
can be called.
