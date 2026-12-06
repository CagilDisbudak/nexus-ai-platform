"""Agent and skill registries: versioned, workspace-scoped, validated (AGT-001, SKL-001 to SKL-003)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_agents.api.deps import CONFIGURE, READ, audit, authorize, get_session, get_state, owned
from nexus_agents.clients import UpstreamError
from nexus_agents.defaults import DEFAULT_SETS, SDLC_PULL_REQUEST_TOOL
from nexus_agents.models import Agent, AgentVersion, Skill, SkillVersion
from nexus_agents.schemas import (
    AgentConfig,
    AgentCreate,
    AgentOut,
    AgentUpdate,
    AgentVersionCreate,
    AgentVersionOut,
    CatalogSkill,
    EffectiveTools,
    SkillCreate,
    SkillOut,
    SkillValidateRequest,
    SkillValidation,
    SkillVersionCreate,
    SkillVersionDetail,
    SkillVersionOut,
)
from nexus_agents.skills import (
    SkillValidationError,
    effective_tools,
    load_catalog,
    parse,
    version_key,
)
from nexus_common.ids import uuid7
from nexus_service.authz import AuthContext, extract_credential
from nexus_service.errors import ProblemError

router = APIRouter(prefix="/api/v1/agents", tags=["registry"])
Session = Annotated[AsyncSession, Depends(get_session)]


# --- agents -------------------------------------------------------------------------------------------------


async def _skill_versions(
    session: AsyncSession, workspace_id: uuid.UUID, ids: list[Any]
) -> list[SkillVersion]:
    if not ids:
        return []
    wanted = [uuid.UUID(str(i)) for i in ids]
    rows = list(
        (
            await session.execute(
                select(SkillVersion).where(
                    SkillVersion.id.in_(wanted), SkillVersion.workspace_id == workspace_id
                )
            )
        ).scalars()
    )
    if len(rows) != len(set(wanted)):
        raise ProblemError(
            400,
            "validation_error",
            "Every skill must be a skill version of this workspace.",
            errors=[
                {
                    "field": "config.skills",
                    "code": "unknown_skill_version",
                    "message": "Unknown skill version.",
                }
            ],
        )
    return rows


async def _check_config(
    request: Request, session: AsyncSession, workspace_id: uuid.UUID, config: AgentConfig
) -> None:
    await _skill_versions(session, workspace_id, list(config.skills))
    if not config.mcp_tools:
        return
    try:
        catalog = await get_state(request).rt.hub.catalog(
            extract_credential(request), workspace_id=workspace_id
        )
    except UpstreamError as exc:
        if exc.status in {401, 403, 404}:
            raise ProblemError(
                403, "permission_denied", "Assigning MCP tools requires integration:read."
            ) from exc
        raise ProblemError(
            503,
            "mcp_hub_unavailable",
            "The MCP hub is unavailable, so MCP tools cannot be checked.",
        ) from exc
    unknown = sorted(set(config.mcp_tools) - {entry["name"] for entry in catalog})
    if unknown:
        raise ProblemError(
            400,
            "validation_error",
            f"These MCP tools are not enabled in this workspace: {', '.join(unknown)}.",
            errors=[
                {"field": "config.mcp_tools", "code": "unknown_mcp_tool", "message": name}
                for name in unknown
            ],
        )


async def agent_out(session: AsyncSession, agent: Agent) -> AgentOut:
    version = (
        await session.get(AgentVersion, agent.current_version_id)
        if agent.current_version_id
        else None
    )
    tools = None
    if version is not None:
        skills = await _skill_versions(
            session, agent.workspace_id, version.config.get("skills", [])
        )
        granted, extra = effective_tools(
            version.config.get("tools", []), [s.allowed_tools for s in skills]
        )
        tools = EffectiveTools(tools=granted, requested_by_skills_but_not_granted=extra)
    return AgentOut(
        id=agent.id,
        organization_id=agent.organization_id,
        workspace_id=agent.workspace_id,
        key=agent.key,
        name=agent.name,
        description=agent.description,
        current_version=AgentVersionOut.model_validate(version) if version else None,
        effective_tools=tools,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
    )


async def _add_version(
    session: AsyncSession, agent: Agent, config: AgentConfig, notes: str, auth: AuthContext
) -> AgentVersion:
    agent.latest_version_number += 1
    version = AgentVersion(
        id=uuid7(),
        organization_id=agent.organization_id,
        workspace_id=agent.workspace_id,
        agent_id=agent.id,
        version=agent.latest_version_number,
        config=config.model_dump(mode="json"),
        notes=notes,
        created_by=auth.user_id,
    )
    session.add(version)
    await session.flush()
    agent.current_version_id = version.id
    return version


@router.get("", response_model=list[AgentOut])
async def list_agents(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[AgentOut]:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    rows = await session.execute(
        select(Agent)
        .where(
            Agent.organization_id == auth.organization_id,
            Agent.workspace_id == workspace_id,
            Agent.archived_at.is_(None),
        )
        .order_by(Agent.name)
    )
    return [await agent_out(session, agent) for agent in rows.scalars()]


@router.post("", response_model=AgentOut, status_code=201)
async def create_agent(request: Request, session: Session, body: AgentCreate) -> AgentOut:
    auth = await authorize(request, CONFIGURE, workspace_id=body.workspace_id)
    organization_id, workspace_id, _ = auth.workspace_scope()
    await _check_config(request, session, workspace_id, body.config)
    agent = Agent(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        key=body.key,
        name=body.name,
        description=body.description.strip(),
        latest_version_number=0,
        created_by=auth.user_id,
    )
    session.add(agent)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", f"An agent with key {body.key!r} already exists here."
        ) from exc
    version = await _add_version(session, agent, body.config, body.notes, auth)
    audit(
        session,
        auth=auth,
        action="agent.created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="agent",
        resource_id=agent.id,
        metadata={"key": agent.key, "version": version.version, "tools": body.config.tools},
    )
    await session.commit()
    return await agent_out(session, agent)


@router.post("/defaults", response_model=list[AgentOut])
async def install_defaults(
    request: Request,
    session: Session,
    workspace_id: Annotated[uuid.UUID, Query()],
    agent_set: Annotated[Literal["core", "sdlc"], Query(alias="set")] = "core",
) -> list[AgentOut]:
    """Install the missing agents of a default set; existing keys are left alone.

    `core`: Research and Supervisor. `sdlc`: Code Intelligence, Architect, Developer, QA, Security, Reviewer,
    Documentation, and the Agentic SDLC lead, which also gets the demo pull request tool when it is enabled.
    """
    auth = await authorize(request, CONFIGURE, workspace_id=workspace_id)
    organization_id, _, _ = auth.workspace_scope()
    existing = set(
        (
            await session.execute(
                select(Agent.key).where(
                    Agent.workspace_id == workspace_id, Agent.archived_at.is_(None)
                )
            )
        ).scalars()
    )
    templates = [dict(t) for t in DEFAULT_SETS[agent_set]]
    if agent_set == "sdlc":
        try:
            catalog = await get_state(request).rt.hub.catalog(
                extract_credential(request), workspace_id=workspace_id
            )
        except UpstreamError:
            catalog = []
        if any(entry["name"] == SDLC_PULL_REQUEST_TOOL for entry in catalog):
            for template in templates:
                if template["key"] == "sdlc":
                    template["config"] = {
                        **template["config"],
                        "mcp_tools": [SDLC_PULL_REQUEST_TOOL],
                    }
    installed: list[Agent] = []
    for template in templates:
        if template["key"] in existing:
            continue
        agent = Agent(
            id=uuid7(),
            organization_id=organization_id,
            workspace_id=workspace_id,
            key=template["key"],
            name=template["name"],
            description=template["description"],
            latest_version_number=0,
            created_by=auth.user_id,
        )
        session.add(agent)
        await session.flush()
        await _add_version(
            session, agent, AgentConfig.model_validate(template["config"]), "Default agent", auth
        )
        installed.append(agent)
    if installed:
        audit(
            session,
            auth=auth,
            action="agent.defaults_installed",
            organization_id=organization_id,
            workspace_id=workspace_id,
            metadata={"keys": [a.key for a in installed]},
        )
    await session.commit()
    return [await agent_out(session, agent) for agent in installed]


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(request: Request, session: Session, agent_id: uuid.UUID) -> AgentOut:
    agent, _ = await owned(request, session, Agent, agent_id, READ)
    return await agent_out(session, agent)


@router.patch("/{agent_id}", response_model=AgentOut)
async def update_agent(
    request: Request, session: Session, agent_id: uuid.UUID, body: AgentUpdate
) -> AgentOut:
    agent, auth = await owned(request, session, Agent, agent_id, CONFIGURE)
    changes = {}
    for field, raw in body.changes().items():
        value = raw.strip() if isinstance(raw, str) else raw
        if getattr(agent, field) != value:
            changes[field] = {"from": getattr(agent, field), "to": value}
            setattr(agent, field, value)
    if changes:
        audit(
            session,
            auth=auth,
            action="agent.updated",
            organization_id=agent.organization_id,
            workspace_id=agent.workspace_id,
            resource_type="agent",
            resource_id=agent.id,
            metadata={"changes": changes},
        )
        await session.commit()
    return await agent_out(session, agent)


@router.delete("/{agent_id}", status_code=204)
async def archive_agent(request: Request, session: Session, agent_id: uuid.UUID) -> Response:
    """Archive an agent: it disappears from listings and cannot run; its executions stay inspectable."""
    agent, auth = await owned(request, session, Agent, agent_id, CONFIGURE)
    agent.archived_at = func.now()
    audit(
        session,
        auth=auth,
        action="agent.archived",
        organization_id=agent.organization_id,
        workspace_id=agent.workspace_id,
        resource_type="agent",
        resource_id=agent.id,
        metadata={"key": agent.key},
    )
    await session.commit()
    return Response(status_code=204)


@router.get("/{agent_id}/versions", response_model=list[AgentVersionOut])
async def list_versions(
    request: Request, session: Session, agent_id: uuid.UUID
) -> list[AgentVersionOut]:
    agent, _ = await owned(request, session, Agent, agent_id, READ)
    rows = await session.execute(
        select(AgentVersion)
        .where(AgentVersion.agent_id == agent.id)
        .order_by(AgentVersion.version.desc())
    )
    return [AgentVersionOut.model_validate(v) for v in rows.scalars()]


@router.post("/{agent_id}/versions", response_model=AgentVersionOut, status_code=201)
async def create_version(
    request: Request, session: Session, agent_id: uuid.UUID, body: AgentVersionCreate
) -> AgentVersionOut:
    """Publish a new immutable version; it becomes the current version for new executions."""
    agent, auth = await owned(request, session, Agent, agent_id, CONFIGURE)
    await _check_config(request, session, agent.workspace_id, body.config)
    locked = (
        await session.execute(select(Agent).where(Agent.id == agent.id).with_for_update())
    ).scalar_one()
    version = await _add_version(session, locked, body.config, body.notes, auth)
    audit(
        session,
        auth=auth,
        action="agent.version_created",
        organization_id=agent.organization_id,
        workspace_id=agent.workspace_id,
        resource_type="agent",
        resource_id=agent.id,
        metadata={"version": version.version, "tools": body.config.tools},
    )
    await session.commit()
    return AgentVersionOut.model_validate(version)


# --- skills -------------------------------------------------------------------------------------------------

skills_router = APIRouter(prefix="/api/v1/agents/skills", tags=["skills"])


def _version_out(skill: Skill, version: SkillVersion) -> SkillVersionOut:
    return SkillVersionOut(
        id=version.id,
        skill_id=skill.id,
        version=version.version,
        description=str(version.metadata_.get("description", "")),
        allowed_tools=version.allowed_tools,
        security_classification=version.security_classification,
        input_schema=version.input_schema,
        output_schema=version.output_schema,
        instructions=version.instructions,
        skill_md=version.skill_md,
        files=sorted(version.files),
        warnings=version.warnings,
        content_hash=version.content_hash,
        created_at=version.created_at,
    )


async def skill_out(session: AsyncSession, skill: Skill) -> SkillOut:
    latest = (
        await session.get(SkillVersion, skill.latest_version_id)
        if skill.latest_version_id
        else None
    )
    return SkillOut(
        id=skill.id,
        workspace_id=skill.workspace_id,
        name=skill.name,
        description=skill.description,
        latest_version=_version_out(skill, latest) if latest else None,
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    )


def _parse(skill_md: str, files: dict[str, str]) -> Any:
    try:
        return parse(skill_md, files)
    except SkillValidationError as exc:
        raise ProblemError(
            400,
            "invalid_skill",
            "The skill package is not valid.",
            errors=[
                {"field": "skill_md", "code": "invalid", "message": message}
                for message in exc.errors
            ],
            extra={"warnings": exc.warnings},
        ) from exc


async def _store_version(
    session: AsyncSession, skill: Skill, parsed: Any, auth: AuthContext
) -> SkillVersion:
    if skill.latest_version_id is not None:
        latest = await session.get(SkillVersion, skill.latest_version_id)
        if latest is not None and version_key(parsed.version) <= version_key(latest.version):
            raise ProblemError(
                409,
                "version_not_newer",
                f"Version {parsed.version} is not newer than {latest.version}.",
            )
    version = SkillVersion(
        id=uuid7(),
        organization_id=skill.organization_id,
        workspace_id=skill.workspace_id,
        skill_id=skill.id,
        version=parsed.version,
        skill_md="",
        instructions=parsed.instructions,
        metadata_=parsed.metadata,
        allowed_tools=parsed.allowed_tools,
        security_classification=parsed.security_classification,
        input_schema=parsed.input_schema,
        output_schema=parsed.output_schema,
        files=parsed.files,
        warnings=parsed.warnings,
        content_hash=parsed.content_hash,
        created_by=auth.user_id,
    )
    session.add(version)
    await session.flush()
    skill.latest_version_id = version.id
    skill.description = parsed.description
    return version


@skills_router.post("/validate", response_model=SkillValidation)
async def validate_skill(request: Request, body: SkillValidateRequest) -> SkillValidation:
    """Dry-run validation of a package (authenticated; nothing is stored)."""
    await get_state(request).rt.authorizer.authorize(
        extract_credential(request), organization_id=None, workspace_id=None
    )
    try:
        parsed = parse(body.skill_md, {f.path: f.content for f in body.files})
    except SkillValidationError as exc:
        return SkillValidation(valid=False, errors=exc.errors, warnings=exc.warnings, metadata=None)
    return SkillValidation(
        valid=True,
        errors=[],
        warnings=parsed.warnings,
        metadata={**parsed.metadata, "content_hash": parsed.content_hash},
    )


@skills_router.get("", response_model=list[SkillOut])
async def list_skills(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[SkillOut]:
    auth = await authorize(request, READ, workspace_id=workspace_id)
    rows = await session.execute(
        select(Skill)
        .where(Skill.organization_id == auth.organization_id, Skill.workspace_id == workspace_id)
        .order_by(Skill.name)
    )
    return [await skill_out(session, skill) for skill in rows.scalars()]


@skills_router.post("", response_model=SkillOut, status_code=201)
async def create_skill(request: Request, session: Session, body: SkillCreate) -> SkillOut:
    auth = await authorize(request, CONFIGURE, workspace_id=body.workspace_id)
    organization_id, workspace_id, _ = auth.workspace_scope()
    parsed = _parse(body.skill_md, {f.path: f.content for f in body.files})
    skill = Skill(
        id=uuid7(),
        organization_id=organization_id,
        workspace_id=workspace_id,
        name=parsed.name,
        description=parsed.description,
        created_by=auth.user_id,
    )
    session.add(skill)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ProblemError(
            409, "conflict", f"A skill named {parsed.name!r} already exists; add a version instead."
        ) from exc
    version = await _store_version(session, skill, parsed, auth)
    version.skill_md = body.skill_md
    audit(
        session,
        auth=auth,
        action="skill.created",
        organization_id=organization_id,
        workspace_id=workspace_id,
        resource_type="skill",
        resource_id=skill.id,
        metadata={"name": skill.name, "version": version.version, "warnings": len(parsed.warnings)},
    )
    await session.commit()
    return await skill_out(session, skill)


@skills_router.get("/catalog", response_model=list[CatalogSkill])
async def skill_catalog(
    request: Request, session: Session, workspace_id: Annotated[uuid.UUID, Query()]
) -> list[CatalogSkill]:
    """Bundled example skills (discovery) with the version installed in this workspace, if any."""
    await authorize(request, READ, workspace_id=workspace_id)
    rows = await session.execute(
        select(Skill.name, SkillVersion.version)
        .join(SkillVersion, SkillVersion.id == Skill.latest_version_id)
        .where(Skill.workspace_id == workspace_id)
    )
    installed: dict[str, str] = dict(rows.all())
    entries = load_catalog(get_state(request).rt.settings.skills_catalog_dir)
    return [
        CatalogSkill(
            name=e.skill.name,
            version=e.skill.version,
            description=e.skill.description,
            allowed_tools=e.skill.allowed_tools,
            security_classification=e.skill.security_classification,
            installed_version=installed.get(e.skill.name),
        )
        for e in entries
    ]


@skills_router.post("/catalog/{name}/install", response_model=SkillOut)
async def install_catalog_skill(
    request: Request, session: Session, name: str, workspace_id: Annotated[uuid.UUID, Query()]
) -> SkillOut:
    auth = await authorize(request, CONFIGURE, workspace_id=workspace_id)
    organization_id, _, _ = auth.workspace_scope()
    entry = next(
        (
            e
            for e in load_catalog(get_state(request).rt.settings.skills_catalog_dir)
            if e.skill.name == name
        ),
        None,
    )
    if entry is None:
        raise ProblemError(404, "not_found", f"No bundled skill named {name!r}.")
    skill = (
        await session.execute(
            select(Skill).where(Skill.workspace_id == workspace_id, Skill.name == name)
        )
    ).scalar_one_or_none()
    if skill is None:
        skill = Skill(
            id=uuid7(),
            organization_id=organization_id,
            workspace_id=workspace_id,
            name=name,
            description=entry.skill.description,
            created_by=auth.user_id,
        )
        session.add(skill)
        await session.flush()
    latest = (
        await session.get(SkillVersion, skill.latest_version_id)
        if skill.latest_version_id
        else None
    )
    if latest is None or version_key(entry.skill.version) > version_key(latest.version):
        version = await _store_version(session, skill, entry.skill, auth)
        version.skill_md = (entry.path / "SKILL.md").read_text()
        audit(
            session,
            auth=auth,
            action="skill.installed",
            organization_id=organization_id,
            workspace_id=workspace_id,
            resource_type="skill",
            resource_id=skill.id,
            metadata={"name": name, "version": version.version, "source": "catalog"},
        )
    await session.commit()
    return await skill_out(session, skill)


@skills_router.get("/{skill_id}", response_model=SkillOut)
async def get_skill(request: Request, session: Session, skill_id: uuid.UUID) -> SkillOut:
    skill, _ = await owned(request, session, Skill, skill_id, READ)
    return await skill_out(session, skill)


@skills_router.get("/{skill_id}/versions", response_model=list[SkillVersionOut])
async def list_skill_versions(
    request: Request, session: Session, skill_id: uuid.UUID
) -> list[SkillVersionOut]:
    skill, _ = await owned(request, session, Skill, skill_id, READ)
    rows = list(
        (
            await session.execute(select(SkillVersion).where(SkillVersion.skill_id == skill.id))
        ).scalars()
    )
    rows.sort(key=lambda v: version_key(v.version), reverse=True)
    return [_version_out(skill, v) for v in rows]


@skills_router.get("/{skill_id}/versions/{version_id}", response_model=SkillVersionDetail)
async def get_skill_version(
    request: Request, session: Session, skill_id: uuid.UUID, version_id: uuid.UUID
) -> SkillVersionDetail:
    """One version with its original SKILL.md and package files, e.g. to start the next version from it."""
    skill, _ = await owned(request, session, Skill, skill_id, READ)
    version = await session.get(SkillVersion, version_id)
    if version is None or version.skill_id != skill.id:
        raise ProblemError(404, "not_found", "Not found.")
    return SkillVersionDetail(
        **_version_out(skill, version).model_dump(), file_contents=dict(version.files)
    )


@skills_router.post("/{skill_id}/versions", response_model=SkillVersionOut, status_code=201)
async def create_skill_version(
    request: Request, session: Session, skill_id: uuid.UUID, body: SkillVersionCreate
) -> SkillVersionOut:
    skill, auth = await owned(request, session, Skill, skill_id, CONFIGURE)
    parsed = _parse(body.skill_md, {f.path: f.content for f in body.files})
    if parsed.name != skill.name:
        raise ProblemError(
            400, "validation_error", f"The package is named {parsed.name!r}, not {skill.name!r}."
        )
    locked = (
        await session.execute(select(Skill).where(Skill.id == skill.id).with_for_update())
    ).scalar_one()
    version = await _store_version(session, locked, parsed, auth)
    version.skill_md = body.skill_md
    audit(
        session,
        auth=auth,
        action="skill.version_created",
        organization_id=skill.organization_id,
        workspace_id=skill.workspace_id,
        resource_type="skill",
        resource_id=skill.id,
        metadata={"version": version.version},
    )
    await session.commit()
    return _version_out(locked, version)
