"""Docker Engine backend: creates, drives, lists, and removes sandbox containers (ADR-0030).

Every container gets the same isolation, set here and nowhere else: the unprivileged sandbox user, a read-only root
filesystem with tmpfs ``/workspace`` and ``/tmp`` (Docker adds ``noexec,nosuid,nodev``), no network, no Linux
capabilities, ``no-new-privileges``, PID, memory (without swap), CPU, open-file, and core-dump limits, a minimal
environment, no mounts from the host, and labels that let the reaper find its own containers and nothing else.

Commands run through the exec API without a shell. Output is read from the attached stream with a hard deadline and
a byte cap per stream (the rest is drained and dropped), so a noisy or hanging command can neither exhaust the
runner's memory nor block it. docker-py is synchronous; the async methods run it in worker threads.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO, Any

import docker  # type: ignore[import-untyped]
from docker.errors import APIError, DockerException, ImageNotFound, NotFound  # type: ignore[import-untyped]
from docker.types import Ulimit  # type: ignore[import-untyped]

from nexus_sandbox.config import Settings

SANDBOX_USER = "10001:10001"
WORKSPACE = "/workspace"
# The sandbox's own private tmpfs (never the runner's /tmp).
SANDBOX_TMP = "/tmp"  # noqa: S108  # nosec B108
LABEL = "nexus.sandbox"
ID_LABEL = "nexus.sandbox.id"
INSTANCE_LABEL = "nexus.sandbox.instance"
WORKSPACE_LABEL = "nexus.workspace"
ORGANIZATION_LABEL = "nexus.organization"
SANDBOX_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": SANDBOX_TMP,
    "LANG": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_AUTHOR_NAME": "NexusAI Sandbox",
    "GIT_AUTHOR_EMAIL": "sandbox@nexusai.invalid",
    "GIT_COMMITTER_NAME": "NexusAI Sandbox",
    "GIT_COMMITTER_EMAIL": "sandbox@nexusai.invalid",
}
_CHUNK = 65_536
_SAFETY_MARGIN_SECONDS = 30.0


class BackendError(RuntimeError):
    """The Docker Engine refused or failed an operation."""


class ContainerGoneError(BackendError):
    """The sandbox container no longer exists or is not running."""


class _DeadlineError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ContainerSpec:
    sandbox_id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    lifetime_seconds: int


@dataclass(frozen=True, slots=True)
class ContainerInfo:
    id: str
    sandbox_id: str | None
    created: datetime
    running: bool


@dataclass(frozen=True, slots=True)
class ExecResult:
    exit_code: int | None
    stdout: bytes
    stderr: bytes
    stdout_truncated: bool
    stderr_truncated: bool
    deadline_exceeded: bool
    duration_ms: int

    def text(self, stream: str = "stdout") -> str:
        data = self.stdout if stream == "stdout" else self.stderr
        return data.decode("utf-8", errors="replace").replace("\x00", "\N{REPLACEMENT CHARACTER}")


def _recv(reader: Any, sock: socket.socket, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _DeadlineError
    sock.settimeout(remaining)
    try:
        chunk: bytes = reader.read1(_CHUNK)
    except TimeoutError as exc:
        raise _DeadlineError from exc
    except OSError:
        return b""  # the daemon closed the connection
    return chunk


class _Output:
    """Capped stdout and stderr; whatever arrived before a deadline is kept."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.buffers = {1: bytearray(), 2: bytearray()}
        self.truncated = {1: False, 2: False}

    def add(self, stream: int, payload: bytes) -> None:
        target = self.buffers.get(stream)
        if target is None:
            return
        room = self.limit - len(target)
        if room > 0:
            target += payload[:room]
        if len(payload) > max(room, 0):
            self.truncated[stream] = True


def _read_frames(reader: Any, sock: socket.socket, deadline: float, output: _Output) -> None:
    """Demultiplex Docker's attach stream (8-byte frame headers) into ``output`` until the stream ends."""
    pending = bytearray()
    while chunk := _recv(reader, sock, deadline):
        pending += chunk
        while len(pending) >= 8:
            stream, size = struct.unpack(">BxxxL", pending[:8])
            if len(pending) < 8 + size:
                break
            output.add(stream, bytes(pending[8 : 8 + size]))
            del pending[: 8 + size]


def _send(sock: socket.socket, data: bytes | IO[bytes], deadline: float) -> None:
    """Write stdin. A process that exits early closes its end; the output still tells what happened."""
    source: IO[bytes] | None = None if isinstance(data, bytes) else data
    view = memoryview(data) if isinstance(data, bytes) else memoryview(b"")
    try:
        while True:
            if source is not None:
                chunk: bytes | memoryview = source.read(_CHUNK)
            else:
                chunk, view = view[:_CHUNK], view[_CHUNK:]
            if not chunk:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _DeadlineError
            sock.settimeout(remaining)
            sock.sendall(chunk)
    except TimeoutError as exc:
        raise _DeadlineError from exc
    except (BrokenPipeError, ConnectionResetError):
        return


def _gone(exc: APIError) -> bool:
    return isinstance(exc, NotFound) or getattr(exc, "status_code", None) == 409


class DockerBackend:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Any = None
        self._guard = threading.Lock()

    def _docker(self) -> Any:
        with self._guard:
            if self._client is None:
                self._client = docker.DockerClient(
                    base_url=self._settings.docker_host,
                    version="1.45",
                    timeout=self._settings.docker_timeout_seconds,
                )
            return self._client

    def labels(self, spec: ContainerSpec) -> dict[str, str]:
        return {
            LABEL: "1",
            ID_LABEL: str(spec.sandbox_id),
            INSTANCE_LABEL: self._settings.instance_name,
            WORKSPACE_LABEL: str(spec.workspace_id),
            ORGANIZATION_LABEL: str(spec.organization_id),
        }

    def limits(self) -> dict[str, Any]:
        s = self._settings
        return {
            "memory_mb": s.memory_limit_mb,
            "cpus": s.cpu_limit,
            "pids": s.pids_limit,
            "workspace_mb": s.workspace_size_mb,
            "tmp_mb": s.tmp_size_mb,
            "network": "none",
        }

    # --- synchronous implementations (run in worker threads) ------------------------------------------------------

    def _ping(self) -> None:
        try:
            self._docker().ping()
        except DockerException as exc:
            raise BackendError(f"Docker Engine unreachable: {type(exc).__name__}") from exc

    def _create(self, spec: ContainerSpec) -> str:
        s = self._settings
        client = self._docker()
        try:
            container = client.containers.create(
                s.sandbox_image,
                command=["sleep", str(spec.lifetime_seconds)],
                name=f"nexus-sandbox-{spec.sandbox_id}",
                hostname="sandbox",
                user=SANDBOX_USER,
                working_dir=WORKSPACE,
                environment=dict(SANDBOX_ENV),
                labels=self.labels(spec),
                read_only=True,
                tmpfs={
                    WORKSPACE: f"rw,size={s.workspace_size_mb}m,uid=10001,gid=10001,mode=0755",
                    SANDBOX_TMP: f"rw,size={s.tmp_size_mb}m,uid=10001,gid=10001",
                },
                network_mode="none",
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                pids_limit=s.pids_limit,
                mem_limit=f"{s.memory_limit_mb}m",
                memswap_limit=f"{s.memory_limit_mb}m",
                nano_cpus=int(s.cpu_limit * 1_000_000_000),
                ipc_mode="private",
                ulimits=[
                    Ulimit(name="nofile", soft=1024, hard=1024),
                    Ulimit(name="core", soft=0, hard=0),
                ],
                init=True,
                auto_remove=False,
            )
        except ImageNotFound as exc:
            raise BackendError(
                f"The sandbox image {s.sandbox_image} is not available on the Docker host."
            ) from exc
        except DockerException as exc:
            raise BackendError(f"Could not create the sandbox container: {exc}") from exc
        try:
            container.start()
        except DockerException as exc:
            self._remove(container.id)
            raise BackendError(f"Could not start the sandbox container: {exc}") from exc
        return str(container.id)

    def _exec(
        self,
        container_id: str,
        argv: list[str],
        stdin: bytes | IO[bytes] | None,
        timeout: float,
        max_output: int,
        environment: dict[str, str] | None,
    ) -> ExecResult:
        api = self._docker().api
        started = time.monotonic()
        deadline = started + timeout
        try:
            exec_id = api.exec_create(
                container_id,
                argv,
                stdout=True,
                stderr=True,
                stdin=stdin is not None,
                tty=False,
                user=SANDBOX_USER,
                workdir=WORKSPACE,
                environment=environment,
            )["Id"]
            # The same request docker-py's exec_start(socket=True) sends, keeping the response so bytes it already
            # buffered after the 101 headers are read through it instead of being lost.
            response = api._post_json(
                api._url("/exec/{0}/start", exec_id),
                headers={"Connection": "Upgrade", "Upgrade": "tcp"},
                data={"Tty": False, "Detach": False},
                stream=True,
            )
            api._raise_for_status(response)
        except APIError as exc:
            if _gone(exc):
                raise ContainerGoneError("The sandbox container is not running.") from exc
            raise BackendError(f"Docker exec failed: {exc}") from exc
        except DockerException as exc:
            raise BackendError(f"Docker exec failed: {type(exc).__name__}") from exc
        reader = response.raw._fp.fp
        sock: socket.socket = reader.raw._sock
        exceeded = False
        output = _Output(max_output)
        try:
            if stdin is not None:
                _send(sock, stdin, deadline)
            _read_frames(reader, sock, deadline, output)
        except _DeadlineError:
            exceeded = True
        finally:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                sock.close()
            with contextlib.suppress(Exception):
                response.close()
        exit_code = None if exceeded else self._exit_code(api, exec_id)
        return ExecResult(
            exit_code=exit_code,
            stdout=bytes(output.buffers[1]),
            stderr=bytes(output.buffers[2]),
            stdout_truncated=output.truncated[1],
            stderr_truncated=output.truncated[2],
            deadline_exceeded=exceeded,
            duration_ms=int((time.monotonic() - started) * 1000),
        )

    @staticmethod
    def _exit_code(api: Any, exec_id: str) -> int | None:
        for _ in range(50):
            info = api.exec_inspect(exec_id)
            if not info.get("Running"):
                code = info.get("ExitCode")
                return int(code) if code is not None else None
            time.sleep(0.1)
        return None

    def _remove(self, container_id: str) -> None:
        try:
            self._docker().api.remove_container(container_id, force=True, v=True)
        except NotFound:
            return
        except APIError as exc:
            if getattr(exc, "status_code", None) == 409:  # removal already in progress
                return
            raise BackendError(f"Could not remove the sandbox container: {exc}") from exc
        except DockerException as exc:
            raise BackendError(f"Could not remove the sandbox container: {exc}") from exc

    def _list(self) -> list[ContainerInfo]:
        """Containers of this runner instance only (both labels must match)."""
        try:
            rows = self._docker().api.containers(
                all=True,
                filters={
                    "label": [f"{LABEL}=1", f"{INSTANCE_LABEL}={self._settings.instance_name}"]
                },
            )
        except DockerException as exc:
            raise BackendError(f"Could not list sandbox containers: {exc}") from exc
        result: list[ContainerInfo] = []
        for row in rows:
            labels = row.get("Labels") or {}
            if (
                labels.get(LABEL) != "1"
                or labels.get(INSTANCE_LABEL) != self._settings.instance_name
            ):
                continue
            result.append(
                ContainerInfo(
                    id=str(row["Id"]),
                    sandbox_id=labels.get(ID_LABEL),
                    created=datetime.fromtimestamp(int(row.get("Created", 0)), UTC),
                    running=row.get("State") == "running",
                )
            )
        return result

    def _inspect(self, container_id: str) -> dict[str, Any]:
        try:
            info: dict[str, Any] = self._docker().api.inspect_container(container_id)
        except NotFound as exc:
            raise ContainerGoneError("The sandbox container does not exist.") from exc
        except DockerException as exc:
            raise BackendError(f"Could not inspect the sandbox container: {exc}") from exc
        return info

    # --- async API ------------------------------------------------------------------------------------------------

    async def ping(self) -> None:
        await asyncio.to_thread(self._ping)

    async def create(self, spec: ContainerSpec) -> str:
        return await asyncio.to_thread(self._create, spec)

    async def exec(
        self,
        container_id: str,
        argv: list[str],
        *,
        timeout: float,
        max_output: int,
        stdin: bytes | IO[bytes] | None = None,
        environment: dict[str, str] | None = None,
    ) -> ExecResult:
        """Run ``argv`` in the container; ``deadline_exceeded`` is set when ``timeout`` passed first."""
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    self._exec, container_id, argv, stdin, timeout, max_output, environment
                ),
                timeout=timeout + _SAFETY_MARGIN_SECONDS,
            )
        except TimeoutError:
            return ExecResult(None, b"", b"", False, False, True, int(timeout * 1000))

    async def remove(self, container_id: str) -> None:
        await asyncio.to_thread(self._remove, container_id)

    async def list_containers(self) -> list[ContainerInfo]:
        return await asyncio.to_thread(self._list)

    async def inspect(self, container_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._inspect, container_id)

    def close(self) -> None:
        with self._guard:
            if self._client is not None:
                with contextlib.suppress(Exception):
                    self._client.close()
                self._client = None
