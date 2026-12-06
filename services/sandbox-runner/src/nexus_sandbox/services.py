"""Business rules of the sandbox runner: create, file operations, patches, allowlisted commands, destroy, reaping.

All tool output (pytest, Bandit, git, files) is untrusted text: it is stored and returned as data, truncated, and
never interpreted beyond the documented report formats.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

# Exception type only; parsing happens in commands.parse_junit.
from xml.etree.ElementTree import ParseError  # nosec B405

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from nexus_common.ids import uuid7
from nexus_sandbox import commands
from nexus_sandbox.archive import ArchiveError, Snapshot, repack
from nexus_sandbox.backend import (
    SANDBOX_TMP,
    WORKSPACE,
    BackendError,
    ContainerGoneError,
    ContainerSpec,
    ExecResult,
)
from nexus_sandbox.helper import (
    EXIT_IS_DIRECTORY,
    EXIT_NO_SPACE,
    EXIT_NOT_FOUND,
    EXIT_REFUSED,
    EXIT_TOO_LARGE,
    helper_argv,
)
from nexus_sandbox.models import LIVE_STATUSES, FileChange, OutboxEvent, Sandbox, SandboxRun
from nexus_sandbox.paths import PathError, patch_paths, workspace_path
from nexus_sandbox.runtime import Runtime
from nexus_sandbox.schemas import (
    DiffOut,
    FileOut,
    FileWrite,
    RunCreate,
    SandboxCreate,
    TreeOut,
)
from nexus_service.authz import AuthContext
from nexus_service.errors import ProblemError
from nexus_service.outbox import enqueue_audit_event, system_actor

logger = structlog.get_logger("nexus.sandbox")
RUNNER_ACTOR = system_actor("sandbox-runner")
TMP = SANDBOX_TMP
_HELPER_TIMEOUT = 60.0
_SETUP_TIMEOUT = 300.0
_GIT_TIMEOUT = 120
_DEADLINE_GRACE = 15.0
_HELPER_OUTPUT = 65_536
_TREE_OUTPUT = 16 * 1024 * 1024
_STAT_OUTPUT = 65_536
_LIFETIME_GRACE_SECONDS = 60
ORPHAN_GRACE = timedelta(minutes=2)


def audit(session: AsyncSession, *, auth: AuthContext | None = None, **fields: Any) -> None:
    if auth is None:
        enqueue_audit_event(session, OutboxEvent, actor=RUNNER_ACTOR, **fields)
    else:
        enqueue_audit_event(session, OutboxEvent, auth=auth, **fields)


def _now() -> datetime:
    return datetime.now(UTC)


def _scope(sandbox: Sandbox) -> dict[str, Any]:
    return {
        "organization_id": sandbox.organization_id,
        "workspace_id": sandbox.workspace_id,
        "resource_type": "sandbox",
        "resource_id": sandbox.id,
    }


def require_ready(sandbox: Sandbox) -> None:
    if sandbox.status != "ready":
        raise ProblemError(
            409,
            "sandbox_not_ready",
            f"The sandbox is {sandbox.status}.",
            extra={"status": sandbox.status},
        )
    if sandbox.expires_at <= _now():
        raise ProblemError(409, "sandbox_expired", "The sandbox has expired.")


async def _refresh_ready(session: AsyncSession, sandbox: Sandbox) -> None:
    """Reload the row (it may have changed while waiting for the lock) and end the read transaction."""
    await session.refresh(sandbox)
    await session.commit()
    require_ready(sandbox)


async def _mark_failed(
    rt: Runtime, sandbox: Sandbox, message: str, auth: AuthContext | None = None
) -> None:
    """Remove the container and record the failure (in its own transaction)."""
    if sandbox.container_id:
        with contextlib.suppress(BackendError):
            await rt.backend.remove(sandbox.container_id)
    now = _now()
    async with rt.sessions() as session, session.begin():
        row = await session.get(Sandbox, sandbox.id, with_for_update=True)
        if row is not None and row.status in LIVE_STATUSES:
            previous = row.status
            row.status, row.error, row.destroyed_at = "failed", message[:1000], now
            audit(
                session,
                auth=auth,
                action="sandbox.created" if previous == "creating" else "sandbox.failed",
                outcome="failure",
                metadata={"error": message[:500], "previous_status": previous},
                **_scope(row),
            )
    for name, value in (("status", "failed"), ("error", message[:1000]), ("destroyed_at", now)):
        set_committed_value(sandbox, name, value)


async def _exec(
    rt: Runtime,
    sandbox: Sandbox,
    argv: list[str],
    *,
    timeout: float,
    max_output: int,
    stdin: Any = None,
    environment: dict[str, str] | None = None,
) -> ExecResult:
    if not sandbox.container_id:
        raise ProblemError(409, "sandbox_not_ready", "The sandbox has no container.")
    try:
        result = await rt.backend.exec(
            sandbox.container_id,
            argv,
            timeout=timeout,
            max_output=max_output,
            stdin=stdin,
            environment=environment,
        )
    except ContainerGoneError as exc:
        await _mark_failed(rt, sandbox, "The sandbox container stopped unexpectedly.")
        raise ProblemError(
            409,
            "sandbox_unavailable",
            "The sandbox container is no longer running; create a new sandbox.",
        ) from exc
    except BackendError as exc:
        logger.warning("sandbox_backend_error", sandbox_id=str(sandbox.id), error=str(exc))
        raise ProblemError(
            503, "sandbox_backend_unavailable", "The sandbox backend is unavailable."
        ) from exc
    if result.deadline_exceeded:
        await _mark_failed(
            rt,
            sandbox,
            "A command did not stop within its deadline; the sandbox was destroyed.",
        )
    return result


async def _helper(
    rt: Runtime,
    sandbox: Sandbox,
    operation: str,
    root: str,
    *args: str,
    stdin: Any = None,
    max_output: int = _HELPER_OUTPUT,
    timeout: float = _HELPER_TIMEOUT,
    path: str = "",
) -> ExecResult:
    result = await _exec(
        rt,
        sandbox,
        helper_argv(operation, root, *args),
        timeout=timeout,
        max_output=max_output,
        stdin=stdin,
    )
    if result.deadline_exceeded:
        raise ProblemError(504, "sandbox_timeout", "The sandbox did not respond in time.")
    code = result.exit_code
    if code == 0:
        return result
    shown = path or "the path"
    errors = {
        EXIT_NOT_FOUND: (404, "file_not_found", f"{shown} does not exist."),
        EXIT_REFUSED: (
            400,
            "path_refused",
            f"{shown} goes through a symbolic link or names a special file; links are not followed.",
        ),
        EXIT_TOO_LARGE: (413, "file_too_large", f"{shown} is larger than the limit."),
        EXIT_IS_DIRECTORY: (400, "is_directory", f"{shown} is a directory."),
        EXIT_NO_SPACE: (409, "workspace_full", "The sandbox workspace is full."),
    }
    status, error_code, detail = errors.get(
        code if code is not None else -1,
        (502, "sandbox_error", f"The sandbox operation failed: {result.text('stderr')[:300]}"),
    )
    raise ProblemError(status, error_code, detail)


def _validated(path: str) -> str:
    try:
        return workspace_path(path)
    except PathError as exc:
        raise ProblemError(400, "invalid_path", str(exc)) from exc


# --- creation ---------------------------------------------------------------------------------------------------


async def _live_for_execution(
    session: AsyncSession, workspace_id: uuid.UUID, execution_id: uuid.UUID
) -> Sandbox | None:
    sandbox: Sandbox | None = await session.scalar(
        select(Sandbox).where(
            Sandbox.workspace_id == workspace_id,
            Sandbox.execution_id == execution_id,
            Sandbox.status.in_(LIVE_STATUSES),
        )
    )
    return sandbox


async def _reuse(rt: Runtime, existing: Sandbox, body: SandboxCreate) -> Sandbox | None:
    """The execution's live sandbox, or ``None`` when it has expired (it is expired now)."""
    if existing.expires_at <= _now():
        async with rt.lock(existing.id):
            await expire(rt, existing.id)
        return None
    if existing.repository_id != body.repository_id or (
        body.version_id is not None and existing.version_id != body.version_id
    ):
        raise ProblemError(
            409,
            "sandbox_conflict",
            "This execution already has a sandbox for another repository or version.",
            extra={"sandbox_id": str(existing.id)},
        )
    if existing.status == "creating":
        raise ProblemError(
            409,
            "sandbox_creating",
            "The sandbox for this execution is still being created; retry shortly.",
            extra={"sandbox_id": str(existing.id)},
            headers={"Retry-After": "5"},
        )
    return existing


async def create_sandbox(
    rt: Runtime, session: AsyncSession, auth: AuthContext, body: SandboxCreate, credential: str
) -> tuple[Sandbox, bool]:
    """Create (or, for an execution that has one, return) a ready sandbox. Returns ``(sandbox, created)``."""
    organization_id, workspace_id, _ = auth.workspace_scope()
    settings = rt.settings
    ttl = body.ttl_seconds or settings.default_ttl_seconds
    if ttl > settings.max_ttl_seconds:
        raise ProblemError(
            400,
            "validation_error",
            f"ttl_seconds must be at most {settings.max_ttl_seconds}.",
            errors=[{"field": "ttl_seconds", "code": "too_large", "message": "Too large."}],
        )
    if body.execution_id is not None:
        existing = await _live_for_execution(session, workspace_id, body.execution_id)
        if existing is not None and (reused := await _reuse(rt, existing, body)) is not None:
            return reused, False
    await session.commit()

    download = await rt.knowledge.fetch_archive(
        credential, repository_id=body.repository_id, version_id=body.version_id
    )
    try:
        snapshot = await asyncio.to_thread(
            repack,
            download.data,
            max_bytes=settings.max_snapshot_bytes,
            max_files=settings.max_snapshot_files,
        )
    except ArchiveError as exc:
        raise ProblemError(422, "invalid_snapshot", str(exc)) from exc
    finally:
        download.close()

    try:
        sandbox = Sandbox(
            id=uuid7(),
            organization_id=organization_id,
            workspace_id=workspace_id,
            repository_id=body.repository_id,
            version_id=download.version_id,
            execution_id=body.execution_id,
            status="creating",
            image=settings.sandbox_image,
            limits=rt.backend.limits(),
            created_by=auth.user_id,
            expires_at=_now() + timedelta(seconds=ttl),
        )
        async with rt.lock(sandbox.id):
            session.add(sandbox)
            try:
                await session.commit()
            except IntegrityError:
                # A concurrent request created the execution's sandbox first.
                await session.rollback()
                rt.forget(sandbox.id)
                existing = (
                    await _live_for_execution(session, workspace_id, body.execution_id)
                    if body.execution_id is not None
                    else None
                )
                reused = await _reuse(rt, existing, body) if existing is not None else None
                if reused is None:
                    raise ProblemError(
                        409, "sandbox_conflict", "Another sandbox was created concurrently."
                    ) from None
                return reused, False
            await _provision(rt, session, auth, sandbox, snapshot, ttl)
        return sandbox, True
    finally:
        snapshot.close()


async def _provision(
    rt: Runtime,
    session: AsyncSession,
    auth: AuthContext,
    sandbox: Sandbox,
    snapshot: Snapshot,
    ttl: int,
) -> None:
    spec = ContainerSpec(
        sandbox_id=sandbox.id,
        organization_id=sandbox.organization_id,
        workspace_id=sandbox.workspace_id,
        lifetime_seconds=ttl + _LIFETIME_GRACE_SECONDS,
    )
    try:
        sandbox.container_id = await rt.backend.create(spec)
    except BackendError as exc:
        logger.warning("sandbox_create_failed", sandbox_id=str(sandbox.id), error=str(exc))
        await session.commit()
        await _mark_failed(rt, sandbox, str(exc)[:500], auth)
        raise ProblemError(
            503,
            "sandbox_backend_unavailable",
            "The sandbox could not be started.",
            extra={"sandbox_id": str(sandbox.id)},
        ) from exc
    await session.commit()
    try:
        base_commit = await _setup(rt, sandbox, snapshot)
    except _SetupError as exc:
        await _mark_failed(rt, sandbox, str(exc), auth)
        raise ProblemError(
            422 if exc.snapshot else 502,
            "sandbox_setup_failed",
            str(exc),
            extra={"sandbox_id": str(sandbox.id)},
        ) from exc
    except ProblemError as exc:
        await _mark_failed(rt, sandbox, exc.detail, auth)
        raise
    sandbox.status = "ready"
    sandbox.base_commit = base_commit
    audit(
        session,
        auth=auth,
        action="sandbox.created",
        metadata={
            "repository_id": str(sandbox.repository_id),
            "version_id": str(sandbox.version_id) if sandbox.version_id else None,
            "execution_id": str(sandbox.execution_id) if sandbox.execution_id else None,
            "image": sandbox.image,
            "files": snapshot.files,
            "bytes": snapshot.total_bytes,
            "ttl_seconds": ttl,
            "base_commit": base_commit,
            "limits": sandbox.limits,
        },
        **_scope(sandbox),
    )
    await session.commit()


class _SetupError(Exception):
    def __init__(self, message: str, *, snapshot: bool = False) -> None:
        super().__init__(message)
        self.snapshot = snapshot


async def _setup(rt: Runtime, sandbox: Sandbox, snapshot: Snapshot) -> str:
    """Extract the snapshot and commit it as the base of every later diff; returns the base commit."""
    extract = await _exec(
        rt,
        sandbox,
        helper_argv("extract", WORKSPACE, str(snapshot.length)),
        timeout=_SETUP_TIMEOUT,
        max_output=_HELPER_OUTPUT,
        stdin=snapshot.data,
    )
    if extract.exit_code != 0:
        reason = (
            "the snapshot does not fit in the sandbox workspace"
            if extract.exit_code == EXIT_NO_SPACE
            else extract.text("stderr")[:300] or "unknown error"
        )
        raise _SetupError(f"Extracting the snapshot failed: {reason}", snapshot=True)
    exclude = commands.GIT_EXCLUDES.encode()
    steps: list[tuple[str, list[str], bytes | None]] = [
        ("git init", commands.timed(commands.git("init", "-q", "-b", "main"), _GIT_TIMEOUT), None),
        (
            "git exclude",
            helper_argv("write", WORKSPACE, ".git/info/exclude", str(len(exclude))),
            exclude,
        ),
        ("git add", commands.timed(commands.git("add", "-A"), _GIT_TIMEOUT), None),
        (
            "git commit",
            commands.timed(
                commands.git("commit", "-q", "--no-verify", "--allow-empty", "-m", "Base snapshot"),
                _GIT_TIMEOUT,
            ),
            None,
        ),
        ("git rev-parse", commands.git("rev-parse", "HEAD"), None),
    ]
    output = ""
    for name, argv, stdin in steps:
        result = await _exec(
            rt,
            sandbox,
            argv,
            timeout=_GIT_TIMEOUT + _DEADLINE_GRACE,
            max_output=_HELPER_OUTPUT,
            stdin=stdin,
        )
        if result.exit_code != 0:
            raise _SetupError(f"{name} failed: {result.text('stderr')[:300]}")
        output = result.text()
    commit = commands.parse_commit(output)
    if commit is None:
        raise _SetupError("The base commit could not be read.")
    return commit


# --- files and patches ------------------------------------------------------------------------------------------


async def read_file(rt: Runtime, sandbox: Sandbox, path: str) -> FileOut:
    require_ready(sandbox)
    clean = _validated(path)
    limit = rt.settings.max_file_bytes
    result = await _helper(
        rt, sandbox, "read", WORKSPACE, clean, str(limit), max_output=limit + 1, path=clean
    )
    if result.stdout_truncated:
        raise ProblemError(413, "file_too_large", f"{clean} is larger than the limit.")
    try:
        content = result.stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProblemError(422, "binary_file", f"{clean} is not UTF-8 text.") from exc
    return FileOut(
        path=clean,
        content=content,
        size=len(result.stdout),
        sha256=hashlib.sha256(result.stdout).hexdigest(),
    )


async def tree(rt: Runtime, sandbox: Sandbox) -> TreeOut:
    require_ready(sandbox)
    result = await _helper(
        rt,
        sandbox,
        "tree",
        WORKSPACE,
        str(rt.settings.max_tree_entries),
        max_output=_TREE_OUTPUT,
    )
    try:
        return TreeOut.model_validate_json(result.stdout)
    except ValueError as exc:
        raise ProblemError(502, "sandbox_error", "The workspace listing was invalid.") from exc


async def write_file(
    rt: Runtime, session: AsyncSession, auth: AuthContext, sandbox: Sandbox, body: FileWrite
) -> FileChange:
    path = _validated(body.path)
    try:
        data = body.content.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ProblemError(400, "invalid_content", "The content is not valid UTF-8 text.") from exc
    if len(data) > rt.settings.max_file_bytes:
        raise ProblemError(
            413, "file_too_large", f"Files are limited to {rt.settings.max_file_bytes} bytes."
        )
    async with rt.lock(sandbox.id):
        await _refresh_ready(session, sandbox)
        result = await _helper(
            rt, sandbox, "write", WORKSPACE, path, str(len(data)), stdin=data, path=path
        )
        info = json.loads(result.stdout)
        change = FileChange(
            id=uuid7(),
            sandbox_id=sandbox.id,
            organization_id=sandbox.organization_id,
            workspace_id=sandbox.workspace_id,
            operation="write",
            path=path,
            size=int(info["size"]),
            sha256=str(info["sha256"]),
            created_by=auth.user_id,
        )
        session.add(change)
        audit(
            session,
            auth=auth,
            action="sandbox.file_written",
            metadata={"path": path, "size": change.size, "sha256": change.sha256},
            **_scope(sandbox),
        )
        await session.commit()
    return change


async def apply_patch(
    rt: Runtime, session: AsyncSession, auth: AuthContext, sandbox: Sandbox, patch: str
) -> list[FileChange]:
    try:
        data = patch.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ProblemError(400, "invalid_patch", "The patch is not valid UTF-8 text.") from exc
    if len(data) > rt.settings.max_file_bytes:
        raise ProblemError(
            413, "patch_too_large", f"Patches are limited to {rt.settings.max_file_bytes} bytes."
        )
    try:
        paths = patch_paths(patch)
    except PathError as exc:
        raise ProblemError(400, "invalid_patch", str(exc)) from exc
    digest = hashlib.sha256(data).hexdigest()
    async with rt.lock(sandbox.id):
        await _refresh_ready(session, sandbox)
        name = f"nexus-patch-{uuid7().hex}.diff"
        patch_file = f"{TMP}/{name}"
        await _helper(rt, sandbox, "write", TMP, name, str(len(data)), stdin=data)
        error = ""
        for argv in (
            commands.git("apply", "--check", "--whitespace=nowarn", patch_file),
            commands.git("apply", "--whitespace=nowarn", patch_file),
        ):
            result = await _exec(
                rt,
                sandbox,
                commands.timed(argv, _GIT_TIMEOUT),
                timeout=_GIT_TIMEOUT + _DEADLINE_GRACE,
                max_output=_HELPER_OUTPUT,
            )
            if result.exit_code != 0:
                error = result.text("stderr")[:2000] or "git apply failed."
                break
        with contextlib.suppress(ProblemError):
            await _exec(rt, sandbox, ["rm", "-f", patch_file], timeout=30, max_output=1024)
        if error:
            audit(
                session,
                auth=auth,
                action="sandbox.patch_rejected",
                outcome="failure",
                metadata={"paths": paths, "patch_sha256": digest, "patch_size": len(data)},
                **_scope(sandbox),
            )
            await session.commit()
            raise ProblemError(422, "patch_rejected", f"The patch does not apply: {error}")
        hashes = json.loads(
            (await _helper(rt, sandbox, "hash", WORKSPACE, *paths, max_output=1_048_576)).stdout
        )
        changes: list[FileChange] = []
        for path in paths:
            info = hashes.get(path) or {}
            changes.append(
                FileChange(
                    id=uuid7(),
                    sandbox_id=sandbox.id,
                    organization_id=sandbox.organization_id,
                    workspace_id=sandbox.workspace_id,
                    operation="patch",
                    path=path,
                    size=info.get("size"),
                    sha256=info.get("sha256"),
                    created_by=auth.user_id,
                )
            )
        session.add_all(changes)
        audit(
            session,
            auth=auth,
            action="sandbox.patch_applied",
            metadata={
                "paths": paths,
                "patch_sha256": digest,
                "patch_size": len(data),
                "files": [{"path": c.path, "size": c.size, "sha256": c.sha256} for c in changes],
            },
            **_scope(sandbox),
        )
        await session.commit()
    return changes


# --- commands ---------------------------------------------------------------------------------------------------


@dataclass
class _Outcome:
    result: ExecResult
    results: dict[str, Any] | None = None
    args: dict[str, Any] = field(default_factory=dict)


async def _read_report(rt: Runtime, sandbox: Sandbox, name: str) -> bytes | None:
    """A report file the tool wrote to /tmp (refusing links), removed afterwards."""
    try:
        result = await _helper(
            rt,
            sandbox,
            "read",
            TMP,
            name,
            str(commands.MAX_REPORT_BYTES),
            max_output=commands.MAX_REPORT_BYTES + 1,
        )
    except ProblemError:
        return None
    finally:
        if sandbox.status == "ready":
            with contextlib.suppress(ProblemError):
                await _exec(rt, sandbox, ["rm", "-f", f"{TMP}/{name}"], timeout=30, max_output=1024)
    return None if result.stdout_truncated else result.stdout


async def _run_tests(rt: Runtime, sandbox: Sandbox, timeout: int) -> _Outcome:
    name = f"nexus-junit-{uuid7().hex}.xml"
    result = await _exec(
        rt,
        sandbox,
        commands.timed(commands.pytest_argv(f"{TMP}/{name}"), timeout),
        timeout=timeout + _DEADLINE_GRACE,
        max_output=rt.settings.max_output_bytes,
    )
    outcome = _Outcome(result, args={"timeout_seconds": timeout})
    if result.deadline_exceeded:
        return outcome
    report = await _read_report(rt, sandbox, name)
    if report is not None:
        try:
            outcome.results = commands.parse_junit(report)
        except (ParseError, ValueError):
            outcome.results = {"error": "The JUnit report could not be parsed."}
    return outcome


async def _run_scan(rt: Runtime, sandbox: Sandbox, timeout: int) -> _Outcome:
    name = f"nexus-bandit-{uuid7().hex}.json"
    result = await _exec(
        rt,
        sandbox,
        commands.timed(commands.bandit_argv(f"{TMP}/{name}"), timeout),
        timeout=timeout + _DEADLINE_GRACE,
        max_output=rt.settings.max_output_bytes,
    )
    outcome = _Outcome(
        result, args={"timeout_seconds": timeout, "excluded": commands.BANDIT_EXCLUDES}
    )
    if result.deadline_exceeded:
        return outcome
    report = await _read_report(rt, sandbox, name)
    if report is not None:
        try:
            outcome.results = commands.parse_bandit(report)
        except ValueError:
            outcome.results = {"error": "The Bandit report could not be parsed."}
    return outcome


async def compute_diff(
    rt: Runtime, sandbox: Sandbox, timeout: int = _GIT_TIMEOUT
) -> tuple[DiffOut, ExecResult]:
    """Changes against the base commit, staged into a private index (the sandbox's own index is untouched)."""
    base = sandbox.base_commit or "HEAD"
    index = f"{TMP}/nexus-index-{uuid7().hex}"
    environment = {"GIT_INDEX_FILE": index}
    steps: list[ExecResult] = []
    try:
        for argv, limit in (
            (commands.git("add", "-A"), _HELPER_OUTPUT),
            (
                commands.git("diff", "--cached", "--no-ext-diff", "--no-color", base),
                rt.settings.max_output_bytes,
            ),
            (commands.git("diff", "--cached", "--stat", base), _STAT_OUTPUT),
        ):
            result = await _exec(
                rt,
                sandbox,
                commands.timed(argv, timeout),
                timeout=timeout + _DEADLINE_GRACE,
                max_output=limit,
                environment=environment,
            )
            if result.deadline_exceeded or result.exit_code != 0:
                raise ProblemError(
                    502,
                    "diff_failed",
                    f"git failed to compute the diff: {result.text('stderr')[:300]}",
                )
            steps.append(result)
    finally:
        if sandbox.status == "ready":
            with contextlib.suppress(ProblemError):
                await _exec(rt, sandbox, ["rm", "-f", index], timeout=30, max_output=1024)
    diff, stat = steps[1], steps[2]
    summary = commands.parse_stat(stat.text())
    return (
        DiffOut(
            base_commit=base,
            diff=diff.text(),
            stat=stat.text(),
            truncated=diff.stdout_truncated,
            **summary,
        ),
        diff,
    )


async def _run_diff(rt: Runtime, sandbox: Sandbox, timeout: int) -> _Outcome:
    out, result = await compute_diff(rt, sandbox, timeout)
    return _Outcome(
        result,
        results={
            "base_commit": out.base_commit,
            "stat": out.stat,
            "files_changed": out.files_changed,
            "insertions": out.insertions,
            "deletions": out.deletions,
            "truncated": out.truncated,
        },
        args={"timeout_seconds": timeout},
    )


async def _run_commit(rt: Runtime, sandbox: Sandbox, timeout: int, message: str) -> _Outcome:
    add = await _exec(
        rt,
        sandbox,
        commands.timed(commands.git("add", "-A"), timeout),
        timeout=timeout + _DEADLINE_GRACE,
        max_output=_HELPER_OUTPUT,
    )
    args = {"timeout_seconds": timeout, "message": message}
    if add.deadline_exceeded or add.exit_code != 0:
        return _Outcome(add, results={"committed": False, "commit": None}, args=args)
    commit = await _exec(
        rt,
        sandbox,
        commands.timed(commands.git("commit", "-q", "--no-verify", "-m", message), timeout),
        timeout=timeout + _DEADLINE_GRACE,
        max_output=rt.settings.max_output_bytes,
    )
    commit_id = None
    if commit.exit_code == 0:
        head = await _exec(
            rt,
            sandbox,
            commands.git("rev-parse", "HEAD"),
            timeout=30,
            max_output=_HELPER_OUTPUT,
        )
        commit_id = commands.parse_commit(head.text())
    return _Outcome(
        commit,
        results={"committed": commit_id is not None, "commit": commit_id, "message": message},
        args=args,
    )


async def _cleanup(rt: Runtime, sandbox: Sandbox) -> int:
    """Kill processes the command left behind (for example detached children), so runs stay independent."""
    if sandbox.status != "ready":
        return 0
    try:
        result = await _helper(rt, sandbox, "cleanup", WORKSPACE)
        return int(json.loads(result.stdout).get("killed", 0))
    except (ProblemError, ValueError):
        return 0


def _summary(command: str, results: dict[str, Any] | None) -> dict[str, Any]:
    """Counts only: audit metadata never carries tool output."""
    if not results:
        return {}
    keys = {
        "tests": ("passed", "failed", "errors", "skipped", "total"),
        "security_scan": ("counts", "total"),
        "diff": ("files_changed", "insertions", "deletions"),
        "commit": ("committed", "commit"),
    }[command]
    return {key: results[key] for key in keys if key in results}


async def run_command(
    rt: Runtime, session: AsyncSession, auth: AuthContext, sandbox: Sandbox, body: RunCreate
) -> SandboxRun:
    settings = rt.settings
    timeout = min(
        body.timeout_seconds or settings.command_timeout_seconds,
        settings.max_command_timeout_seconds,
    )
    async with rt.lock(sandbox.id):
        await _refresh_ready(session, sandbox)
        if body.command == "tests":
            outcome = await _run_tests(rt, sandbox, timeout)
        elif body.command == "security_scan":
            outcome = await _run_scan(rt, sandbox, timeout)
        elif body.command == "diff":
            outcome = await _run_diff(rt, sandbox, timeout)
        else:
            outcome = await _run_commit(rt, sandbox, timeout, (body.message or "").strip())
        result = outcome.result
        leftovers = await _cleanup(rt, sandbox)
        if leftovers:
            outcome.args["killed_leftover_processes"] = leftovers
        timed_out = result.deadline_exceeded or result.exit_code in commands.TIMEOUT_EXIT_CODES
        run = SandboxRun(
            id=uuid7(),
            sandbox_id=sandbox.id,
            organization_id=sandbox.organization_id,
            workspace_id=sandbox.workspace_id,
            command=body.command,
            args=outcome.args,
            exit_code=result.exit_code,
            timed_out=timed_out,
            duration_ms=result.duration_ms,
            stdout=result.text(),
            stderr=result.text("stderr"),
            stdout_truncated=result.stdout_truncated,
            stderr_truncated=result.stderr_truncated,
            results=outcome.results,
            created_by=auth.user_id,
        )
        session.add(run)
        audit(
            session,
            auth=auth,
            action="sandbox.command_run",
            outcome="failure" if timed_out else "success",
            metadata={
                "run_id": str(run.id),
                "command": body.command,
                "exit_code": result.exit_code,
                "timed_out": timed_out,
                "duration_ms": result.duration_ms,
                **_summary(body.command, outcome.results),
            },
            **_scope(sandbox),
        )
        await session.commit()
    return run


# --- destruction and reaping ------------------------------------------------------------------------------------


async def destroy(rt: Runtime, session: AsyncSession, auth: AuthContext, sandbox: Sandbox) -> None:
    async with rt.lock(sandbox.id):
        await session.refresh(sandbox)
        if sandbox.status in ("destroyed", "expired"):
            await session.commit()
            return
        if sandbox.container_id:
            try:
                await rt.backend.remove(sandbox.container_id)
            except BackendError as exc:
                raise ProblemError(
                    503, "sandbox_backend_unavailable", "The sandbox could not be removed."
                ) from exc
        previous = sandbox.status
        sandbox.status = "destroyed"
        sandbox.destroyed_at = _now()
        audit(
            session,
            auth=auth,
            action="sandbox.destroyed",
            metadata={"previous_status": previous},
            **_scope(sandbox),
        )
        await session.commit()
    rt.forget(sandbox.id)


async def expire(rt: Runtime, sandbox_id: uuid.UUID) -> bool:
    """Destroy a live sandbox past its expiry (the caller holds its lock)."""
    async with rt.sessions() as session, session.begin():
        row = await session.get(Sandbox, sandbox_id, with_for_update=True)
        if row is None or row.status not in LIVE_STATUSES or row.expires_at > _now():
            return False
        if row.container_id:
            try:
                await rt.backend.remove(row.container_id)
            except BackendError as exc:
                logger.warning("sandbox_expire_failed", sandbox_id=str(row.id), error=str(exc))
                return False
        row.status, row.destroyed_at = "expired", _now()
        audit(session, action="sandbox.expired", **_scope(row))
    return True


async def reap(rt: Runtime) -> dict[str, int]:
    """Expire sandboxes past their TTL, fail sandboxes whose container stopped, and remove orphaned containers.

    Only containers labeled ``nexus.sandbox=1`` *and* this runner's ``nexus.sandbox.instance`` are considered.
    """
    now = _now()
    counts = {"expired": 0, "stopped": 0, "orphans_removed": 0}
    async with rt.sessions() as session:
        due = list(
            await session.scalars(
                select(Sandbox.id).where(
                    Sandbox.status.in_(LIVE_STATUSES), Sandbox.expires_at <= now
                )
            )
        )
    for sandbox_id in due:
        lock = rt.lock(sandbox_id)
        if lock.locked():
            continue  # being created or used; next round
        async with lock:
            counts["expired"] += int(await expire(rt, sandbox_id))
        rt.forget(sandbox_id)

    containers = await rt.backend.list_containers()
    async with rt.sessions() as session:
        live = {
            str(row.id): row
            for row in await session.scalars(
                select(Sandbox).where(Sandbox.status.in_(LIVE_STATUSES))
            )
        }
    running = {c.sandbox_id for c in containers if c.running}
    failed_now: set[str] = set()
    for key, sandbox in live.items():
        if (
            sandbox.status == "ready"
            and key not in running
            and now - sandbox.created_at > ORPHAN_GRACE
            and not rt.lock(sandbox.id).locked()
        ):
            await _mark_failed(rt, sandbox, "The sandbox container stopped unexpectedly.")
            failed_now.add(key)
            counts["stopped"] += 1
            rt.forget(sandbox.id)
    for container in containers:
        owner = live.get(container.sandbox_id or "")
        if container.sandbox_id in failed_now:
            continue  # removed while recording the failure
        if owner is not None and (container.running or owner.status == "creating"):
            continue
        if now - container.created < ORPHAN_GRACE:
            continue
        try:
            await rt.backend.remove(container.id)
        except BackendError as exc:
            logger.warning("orphan_remove_failed", container_id=container.id, error=str(exc))
            continue
        counts["orphans_removed"] += 1
        logger.info("orphan_removed", container_id=container.id, sandbox_id=container.sandbox_id)
    return counts
