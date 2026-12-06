"""Validation and re-packing of repository snapshots before they enter a sandbox.

Snapshots come from the knowledge engine as tar.gz. Only regular files and directories with safe relative names
are accepted; links, devices, absolute paths, and ``..`` are refused, ``.git`` entries are dropped (the runner
creates its own repository), and the uncompressed size and member count are bounded while streaming, so a
decompression bomb stops early. The result is a fresh, uncompressed tar owned by the sandbox user.
"""

from __future__ import annotations

import gzip
import io
import tarfile
import tempfile
from dataclasses import dataclass
from typing import IO, Any

from nexus_sandbox.paths import PathError, workspace_path

SANDBOX_UID = 10001
_SPOOL_BYTES = 16 * 1024 * 1024
# Headers (including PAX records) may add this much to the declared file sizes before the stream is refused.
_HEADER_ALLOWANCE = 16 * 1024 * 1024


class ArchiveError(ValueError):
    """The snapshot is not an acceptable archive."""


class _Limited(io.RawIOBase):
    """Reads at most ``limit`` bytes from ``source``, then fails (bounds decompressed input)."""

    def __init__(self, source: IO[bytes], limit: int) -> None:
        self._source = source
        self._left = limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        view = memoryview(buffer)
        chunk = self._source.read(len(view))
        if len(chunk) > self._left:
            raise ArchiveError("The snapshot is larger than the sandbox allows.")
        self._left -= len(chunk)
        view[: len(chunk)] = chunk
        return len(chunk)


@dataclass
class Snapshot:
    """A validated, uncompressed tar ready to stream into a sandbox."""

    data: IO[bytes]
    length: int
    files: int
    total_bytes: int
    skipped: int

    def close(self) -> None:
        self.data.close()


def _safe_name(name: str) -> str | None:
    """The member's workspace path, ``None`` for entries to drop (``.git``), or an error."""
    stripped = name.removeprefix("./")
    parts = [p for p in stripped.split("/") if p not in ("", ".")]
    if not parts:
        return None
    if ".git" in parts and ".." not in parts and not stripped.startswith("/"):
        return None
    try:
        return workspace_path(stripped)
    except PathError as exc:
        raise ArchiveError(f"Archive member {name[:200]!r} is not allowed: {exc}") from exc


def repack(source: IO[bytes], *, max_bytes: int, max_files: int) -> Snapshot:
    """Validate a tar or tar.gz stream and write a clean uncompressed tar."""
    magic = source.read(2)
    source.seek(0)
    stream: IO[bytes] = source
    if magic == b"\x1f\x8b":
        stream = gzip.GzipFile(fileobj=source, mode="rb")  # type: ignore[assignment]
    limited = io.BufferedReader(_Limited(stream, max_bytes + _HEADER_ALLOWANCE))
    output: IO[bytes] = tempfile.SpooledTemporaryFile(max_size=_SPOOL_BYTES)  # noqa: SIM115
    files = total = skipped = 0
    try:
        with (
            tarfile.open(fileobj=limited, mode="r|") as archive,
            tarfile.open(fileobj=output, mode="w", format=tarfile.PAX_FORMAT) as clean,
        ):
            for member in archive:
                name = _safe_name(member.name)
                if name is None:
                    skipped += 1
                    continue
                if not (member.isfile() or member.isdir()):
                    raise ArchiveError(
                        f"Archive member {member.name[:200]!r} is a link or special file; only regular files "
                        "and directories are allowed."
                    )
                info = tarfile.TarInfo(name)
                info.uid = info.gid = SANDBOX_UID
                info.uname = info.gname = "sandbox"
                info.mtime = max(0, int(member.mtime))
                if member.isdir():
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    clean.addfile(info)
                    continue
                files += 1
                total += member.size
                if files > max_files:
                    raise ArchiveError(f"The snapshot has more than {max_files} files.")
                if total > max_bytes:
                    raise ArchiveError("The snapshot is larger than the sandbox allows.")
                info.size = member.size
                info.mode = 0o755 if member.mode & 0o111 else 0o644
                clean.addfile(info, archive.extractfile(member))
    except ArchiveError:
        output.close()
        raise
    except (tarfile.TarError, OSError, EOFError, gzip.BadGzipFile) as exc:
        output.close()
        raise ArchiveError(
            f"The snapshot is not a valid tar archive ({type(exc).__name__})."
        ) from exc
    length = output.tell()
    output.seek(0)
    return Snapshot(data=output, length=length, files=files, total_bytes=total, skipped=skipped)
