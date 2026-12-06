"""Repository sources: Git over HTTPS (shallow clone), and the bundled sample repositories.

Git URLs must be absolute ``https://`` URLs without embedded credentials. The host is resolved and refused
when any address is link-local (including cloud metadata endpoints), unspecified, multicast, reserved,
loopback (unless allowed), or private (unless allowed), the same rules as the LLM gateway's provider check
(SEC-006). The check runs when the repository is created and again right before every clone; Git resolves
the host itself afterwards, so DNS rebinding between the check and the clone remains a documented limitation.
Redirects are not followed, so a public host cannot bounce the clone to an internal address.

Clones run ``git clone --depth 1 --no-tags --single-branch`` with only the HTTPS protocol allowed, hooks
disabled, no system or global Git configuration, no terminal prompts, and no LFS downloads, in a temporary
directory, under a wall-clock timeout and a size limit (the process group is killed when either is
exceeded). Submodules are not fetched.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import re
import signal
import socket
import subprocess  # nosec B404 - runs the Git binary with a fixed argument list (no shell)
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from nexus_knowledge.code.snapshot import SourceError
from nexus_knowledge.config import Settings

SAMPLE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
# Branch or tag names: no leading dash (option injection), no "..", no control or shell characters.
GIT_REF = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/-]{1,200}(?<![./])$")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
_OUTPUT_LIMIT = 64 * 1024
_POLL_SECONDS = 0.25
_TRANSIENT_GIT_ERRORS = (
    "could not resolve host",
    "connection timed out",
    "operation timed out",
    "failed to connect",
    "connection reset",
    "early eof",
    "rpc failed",
    "the remote end hung up",
    "returned error: 5",
    "temporary failure",
    "gnutls",
    "ssl_read",
)


def _reject(detail: str) -> SourceError:
    return SourceError("repository_url_not_allowed", detail)


def validate_git_url(url: str) -> str:
    """Syntax rules for Git URLs (no network access)."""
    url = url.strip()
    if len(url) > 2000 or re.search(r"[\x00-\x20\x7f]", url):
        raise _reject("The Git URL contains spaces or control characters, or is too long.")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise _reject("Git repositories must be absolute https:// URLs.")
    if parts.username or parts.password:
        raise _reject(
            "Git URLs must not embed credentials; private repositories are not supported."
        )
    if parts.query or parts.fragment:
        raise _reject("Git URLs must not contain a query string or fragment.")
    if parts.path in {"", "/"}:
        raise _reject("The Git URL must name a repository path.")
    try:
        parts.port  # noqa: B018 - validates the port number
    except ValueError as exc:
        raise _reject("The Git URL has an invalid port.") from exc
    return url


def validate_git_ref(ref: str | None) -> str | None:
    if ref is None or ref.strip() == "":
        return None
    ref = ref.strip()
    if not GIT_REF.match(ref) or ref.endswith(".lock"):
        raise SourceError("invalid_ref", "The Git ref must be a branch or tag name.")
    return ref


def address_allowed(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_private: bool,
    allow_loopback: bool,
) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_link_local or address.is_unspecified or address.is_multicast:
        return False
    if address.is_loopback:  # checked before "reserved": ::1 lies in the reserved ::/8 block
        return allow_loopback
    if address.is_reserved:
        return False
    if address.is_private:
        return allow_private
    return True


def ensure_destination_allowed(url: str, *, allow_private: bool, allow_loopback: bool) -> None:
    """Resolve the URL's host and refuse it if any address is not an allowed destination."""
    parts = urlsplit(validate_git_url(url))
    host = parts.hostname or ""
    try:
        addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [
            ipaddress.ip_address(host)
        ]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parts.port or 443, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError) as exc:
            raise SourceError(
                "repository_unreachable",
                f"The Git host {host!r} cannot be resolved.",
                retryable=True,
            ) from exc
        addresses = [ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]) for info in infos]
    for address in addresses:
        if not address_allowed(address, allow_private=allow_private, allow_loopback=allow_loopback):
            raise _reject(f"The Git host address {address} is not an allowed destination.")


def build_clone_command(git: str, url: str, ref: str | None, destination: Path) -> list[str]:
    command = [
        git,
        "-c", "protocol.allow=never",
        "-c", "protocol.https.allow=always",
        "-c", "core.hooksPath=/dev/null",
        "-c", "core.fsmonitor=false",
        "-c", "credential.helper=",
        "-c", "http.followRedirects=false",
        "-c", "http.lowSpeedLimit=1000",
        "-c", "http.lowSpeedTime=60",
        "-c", "submodule.recurse=false",
        "clone", "--depth", "1", "--no-tags", "--single-branch", "--quiet",
    ]  # fmt: skip
    if ref:
        command += ["--branch", ref]
    return [*command, "--", url, str(destination)]


def git_environment(home: Path) -> dict[str, str]:
    """A minimal environment: no inherited credentials, configuration, or prompts."""
    environment = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    for name in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy"):
        if name in os.environ:  # operator-configured egress proxies only
            environment[name] = os.environ[name]
    return environment


@dataclass(frozen=True, slots=True)
class RunResult:
    returncode: int
    stdout: str
    stderr: str


def directory_size(root: Path) -> int:
    total = 0
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    else:
                        total += entry.stat(follow_symlinks=False).st_size
        except FileNotFoundError:
            continue
    return total


def _kill(process: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def run_limited(
    command: list[str],
    *,
    env: dict[str, str],
    cwd: Path,
    timeout: float,
    watch: Path | None = None,
    max_bytes: int | None = None,
) -> RunResult:
    """Run a command without a shell; kill its process group on timeout or when `watch` grows too big."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(  # noqa: S603  # nosec B603 - fixed argument list, no shell
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        deadline = time.monotonic() + timeout
        while True:
            try:
                returncode = process.wait(timeout=_POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
            if time.monotonic() > deadline:
                _kill(process)
                raise SourceError(
                    "git_timeout", f"The Git operation did not finish within {timeout:.0f} seconds."
                ) from None
            if watch is not None and max_bytes is not None and directory_size(watch) > max_bytes:
                _kill(process)
                raise SourceError(
                    "repository_too_large",
                    f"The repository download exceeded {max_bytes:,} bytes.",
                )
        out.seek(0)
        err.seek(0)
        return RunResult(
            returncode,
            out.read(_OUTPUT_LIMIT).decode(errors="replace"),
            err.read(_OUTPUT_LIMIT).decode(errors="replace"),
        )


def classify_git_failure(stderr: str) -> SourceError:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    summary = (lines[-1] if lines else "git exited with an error")[:300]
    lowered = stderr.lower()
    if any(marker in lowered for marker in _TRANSIENT_GIT_ERRORS):
        return SourceError(
            "repository_unreachable", f"Git could not reach the host: {summary}", retryable=True
        )
    return SourceError("git_clone_failed", f"The repository could not be cloned: {summary}")


def clone_repository(
    url: str, ref: str | None, workdir: Path, settings: Settings
) -> tuple[Path, str | None]:
    """Clone into `workdir/checkout`; returns the checkout and its commit SHA when Git reports one."""
    ensure_destination_allowed(
        url,
        allow_private=settings.code_git_allow_private_networks,
        allow_loopback=settings.code_git_allow_loopback,
    )
    home = workdir / "home"
    home.mkdir(exist_ok=True)
    checkout = workdir / "checkout"
    environment = git_environment(home)
    result = run_limited(
        build_clone_command(settings.code_git_binary, url, validate_git_ref(ref), checkout),
        env=environment,
        cwd=workdir,
        timeout=settings.code_git_timeout_seconds,
        watch=workdir,
        max_bytes=settings.code_git_max_bytes,
    )
    if result.returncode != 0:
        raise classify_git_failure(result.stderr)
    head = run_limited(
        [settings.code_git_binary, "-C", str(checkout), "rev-parse", "HEAD"],
        env=environment,
        cwd=workdir,
        timeout=30,
    )
    sha = head.stdout.strip()
    return checkout, sha if head.returncode == 0 and _SHA.match(sha) else None


def sample_directory(settings: Settings, name: str) -> Path:
    """The directory of a bundled sample repository; refuses names that are not plain identifiers."""
    if not SAMPLE_NAME.match(name):
        raise SourceError("unknown_sample", f"There is no sample repository named {name[:64]!r}.")
    root = Path(settings.code_examples_dir).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_dir():
        raise SourceError("unknown_sample", f"There is no sample repository named {name!r}.")
    return path
