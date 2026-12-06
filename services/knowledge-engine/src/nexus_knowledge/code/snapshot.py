"""Repository snapshots: the normalized file set that is analyzed, searched, and handed to sandboxes.

Every source (Git checkout, uploaded archive, bundled sample) goes through the same `SnapshotBuilder`, which
keeps regular text files and leaves out version-control metadata, vendored dependencies, build output and
caches, binary files, files above the per-file limit, and likely secrets. The result is packed into a
deterministic tar.gz (sorted paths, fixed timestamps and owners), so identical file sets produce identical
archives, and identified by a content hash over the sorted ``sha256  path`` manifest.

Archives are read in memory and never extracted to disk. Absolute paths, ``..`` components, backslashes,
links, devices, and encrypted entries make the whole archive invalid; file count, per-file size, and total
expanded size are limited (zip headers are not trusted: actual decompressed bytes are counted).
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import re
import stat
import tarfile
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

EXCLUDED_DIRECTORIES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "vendor",
        "bower_components",
        "__pycache__",
        ".venv",
        "venv",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".gradle",
        ".idea",
        ".next",
        ".nuxt",
        "dist",
        "build",
        "target",
        "coverage",
        "htmlcov",
        ".eggs",
        "site-packages",
    }
)
_BINARY_SUFFIXES = (
    ".png .jpg .jpeg .gif .bmp .ico .webp .tif .tiff .psd .pdf .zip .gz .tgz .bz2 .xz .7z .rar .jar .war "
    ".ear .class .so .dylib .dll .exe .bin .o .a .lib .pyc .pyo .whl .egg .woff .woff2 .ttf .otf .eot .mp3 "
    ".mp4 .mov .avi .wav .flac .ogg .webm .sqlite .sqlite3 .db .ds_store"
)
BINARY_EXTENSIONS = frozenset(_BINARY_SUFFIXES.split())
SECRET_NAMES = frozenset(
    {".npmrc", ".pypirc", ".netrc", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519"}
)
SECRET_EXTENSIONS = frozenset({".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"})
ENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template", ".env.dist"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DRIVE = re.compile(r"^[A-Za-z]:")
_BINARY_PROBE = 8000
_MAX_PATH = 1000


class SourceError(Exception):
    """A repository source could not be turned into a snapshot. `retryable` marks transient causes."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class SnapshotLimits:
    max_files: int
    max_file_bytes: int
    max_total_bytes: int
    max_extracted_bytes: int


@dataclass(frozen=True, slots=True)
class Snapshot:
    files: dict[str, bytes]
    content_hash: str
    skipped: dict[str, int]

    @property
    def total_bytes(self) -> int:
        return sum(len(data) for data in self.files.values())


def manifest_hash(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(f"{hashlib.sha256(files[path]).hexdigest()}  {path}\n".encode())
    return digest.hexdigest()


def path_problem(path: str) -> str | None:
    """Why a path is unsafe inside an archive (None when it is acceptable)."""
    if not path or path.startswith("/") or _DRIVE.match(path) or "\\" in path:
        return "absolute or non-POSIX path"
    if _CONTROL.search(path):
        return "control characters in path"
    if any(part == ".." for part in path.split("/")):
        return "parent directory reference"
    return None


def exclusion_reason(path: str) -> str | None:
    """Why a (safe, relative) path is left out of snapshots, or None when it is kept."""
    parts = path.split("/")
    if len(path) > _MAX_PATH or any(part in {"", "."} for part in parts):
        return "invalid_path"
    if any(part in EXCLUDED_DIRECTORIES or part.endswith(".egg-info") for part in parts[:-1]):
        return "excluded_directory"
    name = parts[-1].lower()
    suffix = PurePosixPath(name).suffix
    if (
        name in SECRET_NAMES
        or suffix in SECRET_EXTENSIONS
        or ((name == ".env" or name.startswith(".env.")) and name not in ENV_TEMPLATES)
    ):
        return "likely_secret"
    if suffix in BINARY_EXTENSIONS or name in BINARY_EXTENSIONS:
        return "binary"
    return None


@dataclass
class SnapshotBuilder:
    limits: SnapshotLimits
    files: dict[str, bytes] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    _total: int = 0

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def accepts(self, path: str, size: int) -> bool:
        """Check a path and its declared size before its content is read; records why it is skipped."""
        reason = exclusion_reason(path)
        if reason is None and size > self.limits.max_file_bytes:
            reason = "too_large"
        if reason is not None:
            self.skip(reason)
            return False
        return True

    def add(self, path: str, data: bytes) -> None:
        if len(data) > self.limits.max_file_bytes:
            self.skip("too_large")
            return
        if b"\x00" in data[:_BINARY_PROBE]:
            self.skip("binary")
            return
        if path in self.files:
            return
        if len(self.files) >= self.limits.max_files:
            raise SourceError(
                "too_many_files",
                f"The repository has more than {self.limits.max_files:,} files after filtering.",
            )
        self._total += len(data)
        if self._total > self.limits.max_total_bytes:
            raise SourceError(
                "repository_too_large",
                f"The repository's files exceed {self.limits.max_total_bytes:,} bytes after filtering.",
            )
        self.files[path] = data

    def build(self) -> Snapshot:
        if not self.files:
            raise SourceError("empty_repository", "The repository contains no files to analyze.")
        ordered = {path: self.files[path] for path in sorted(self.files)}
        return Snapshot(
            files=ordered, content_hash=manifest_hash(ordered), skipped=dict(self.skipped)
        )


def read_directory(root: Path, limits: SnapshotLimits) -> Snapshot:
    """Snapshot a checked-out directory. Symbolic links are never followed or read."""
    builder = SnapshotBuilder(limits)
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(directory)
        kept = []
        for name in sorted(dirnames):
            if (base / name).is_symlink():
                builder.skip("link")
            elif name in EXCLUDED_DIRECTORIES or name.endswith(".egg-info"):
                builder.skip("excluded_directory")
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            full = base / name
            info = full.lstat()
            if stat.S_ISLNK(info.st_mode):
                builder.skip("link")
                continue
            if not stat.S_ISREG(info.st_mode):
                builder.skip("special_file")
                continue
            relative = full.relative_to(root).as_posix()
            if builder.accepts(relative, info.st_size):
                builder.add(relative, full.read_bytes())
    return builder.build()


def _strip_common_root(
    entries: list[tuple[str, int, bytes | None]],
) -> list[tuple[str, int, bytes | None]]:
    """Archives exported by code hosts wrap everything in one top-level directory; remove it."""
    if not entries:
        return entries
    first = {path.split("/", 1)[0] for path, _, _ in entries}
    if len(first) == 1 and all("/" in path for path, _, _ in entries):
        return [(path.split("/", 1)[1], size, data) for path, size, data in entries]
    return entries


def _unsafe(path: str, reason: str) -> SourceError:
    return SourceError("unsafe_archive", f"The archive entry {path[:200]!r} is refused: {reason}.")


def _read_zip(data: bytes, limits: SnapshotLimits) -> list[tuple[str, int, bytes | None]]:
    entries: list[tuple[str, int, bytes | None]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > limits.max_files * 2:
            raise SourceError("too_many_files", "The archive has too many entries.")
        declared = 0
        for info in infos:
            name = info.filename
            problem = path_problem(name)
            if problem:
                raise _unsafe(name, problem)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise _unsafe(name, "links are not allowed")
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise _unsafe(name, "special files are not allowed")
            if info.flag_bits & 0x1:
                raise SourceError("encrypted_archive", "Encrypted archives are not supported.")
            if info.is_dir():
                continue
            declared += info.file_size
            if declared > limits.max_extracted_bytes:
                raise SourceError(
                    "archive_too_large",
                    f"The archive expands to more than {limits.max_extracted_bytes:,} bytes.",
                )
            path = name.removeprefix("./")
            if info.file_size > limits.max_file_bytes:
                entries.append((path, info.file_size, None))
                continue
            with archive.open(info) as handle:
                content = handle.read(limits.max_file_bytes + 1)
            entries.append((path, len(content), content))
    return entries


def _read_tar(data: bytes, limits: SnapshotLimits) -> list[tuple[str, int, bytes | None]]:
    entries: list[tuple[str, int, bytes | None]] = []
    declared = 0
    count = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            count += 1
            if count > limits.max_files * 2:
                raise SourceError("too_many_files", "The archive has too many entries.")
            name = member.name.removeprefix("./")
            if member.isdir() or name in {"", "."}:
                continue
            problem = path_problem(name)
            if problem:
                raise _unsafe(member.name, problem)
            if member.issym() or member.islnk():
                raise _unsafe(member.name, "links are not allowed")
            if not member.isfile():
                raise _unsafe(member.name, "devices and special files are not allowed")
            declared += member.size
            if declared > limits.max_extracted_bytes:
                raise SourceError(
                    "archive_too_large",
                    f"The archive expands to more than {limits.max_extracted_bytes:,} bytes.",
                )
            if member.size > limits.max_file_bytes:
                entries.append((name, member.size, None))
                continue
            handle = archive.extractfile(member)
            content = handle.read(limits.max_file_bytes + 1) if handle else b""
            entries.append((name, len(content), content))
    return entries


def archive_kind(data: bytes) -> str | None:
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return "zip"
    if data.startswith(b"\x1f\x8b"):
        return "tar.gz"
    return None


def read_archive(data: bytes, limits: SnapshotLimits) -> Snapshot:
    """Snapshot an uploaded zip or tar.gz archive without writing it to disk."""
    kind = archive_kind(data)
    if kind is None:
        raise SourceError("unsupported_archive", "Upload a .zip or .tar.gz archive.")
    try:
        entries = _read_zip(data, limits) if kind == "zip" else _read_tar(data, limits)
    except (zipfile.BadZipFile, tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        raise SourceError("invalid_archive", f"The archive cannot be read: {exc}") from exc
    builder = SnapshotBuilder(limits)
    for path, size, content in _strip_common_root(entries):
        if builder.accepts(path, size) and content is not None:
            builder.add(path, content)
    return builder.build()


def pack(snapshot: Snapshot) -> bytes:
    """A deterministic tar.gz of the snapshot (relative paths, no top-level directory)."""
    buffer = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0, compresslevel=6) as compressed,
        tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive,
    ):
        for path, data in snapshot.files.items():
            info = tarfile.TarInfo(path)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def unpack(data: bytes) -> dict[str, bytes]:
    """Read a snapshot produced by `pack` (only regular files with safe paths are accepted)."""
    files: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                if not member.isfile() or path_problem(member.name):
                    raise SourceError("integrity_error", "The stored snapshot is not valid.")
                handle = archive.extractfile(member)
                files[member.name] = handle.read() if handle else b""
    except (tarfile.TarError, zlib.error, EOFError, OSError) as exc:
        raise SourceError("integrity_error", f"The stored snapshot cannot be read: {exc}") from exc
    return files
