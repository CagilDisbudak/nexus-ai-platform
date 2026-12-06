"""File operations performed inside a sandbox by a fixed Python program.

The sandbox's root filesystem is read-only and its workspace is a tmpfs, which the Docker archive API can neither
write to (``put_archive`` refuses read-only containers) nor read from (``get_archive`` reads the image layers, not
the tmpfs). File operations therefore run as this constant program inside the container
(``python -I -S -c HELPER <op> <root> ...``), never as a shell command, with the client-supplied path as a separate
argument. Every path component is opened with ``O_NOFOLLOW`` relative to the previous directory, so symbolic
links planted by code running in the sandbox are refused instead of followed. ``-I`` keeps the untrusted workspace
off ``sys.path``.

``cleanup`` kills processes a finished command left behind (they are reparented to PID 1, ``docker-init``), except
the container's own ``sleep``; processes started through the exec API are never its targets.

Exit codes: 0 success, 3 not found, 4 refused (symbolic link or special file), 5 too large, 6 is a directory,
7 no space left, 1 other errors (message on stderr).
"""

from __future__ import annotations

from typing import Final

EXIT_OK: Final = 0
EXIT_NOT_FOUND: Final = 3
EXIT_REFUSED: Final = 4
EXIT_TOO_LARGE: Final = 5
EXIT_IS_DIRECTORY: Final = 6
EXIT_NO_SPACE: Final = 7

HELPER: Final = r"""
import errno, hashlib, io, json, os, stat, sys, tarfile

ROOTS = ("/workspace", "/tmp")


class Fail(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def parts_of(path):
    parts = [p for p in path.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise Fail(4, "invalid path")
    return parts


def open_dir(root, parts, create=False):
    if root not in ROOTS:
        raise Fail(4, "invalid root")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    for name in parts:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            child = os.open(name, flags, dir_fd=fd)
        except FileNotFoundError:
            if not create:
                os.close(fd)
                raise
            os.mkdir(name, 0o755, dir_fd=fd)
            child = os.open(name, flags, dir_fd=fd)
        except OSError:
            os.close(fd)
            raise
        os.close(fd)
        fd = child
    return fd


def read_exact(length):
    chunks, received = [], 0
    while received < length:
        chunk = os.read(0, min(length - received, 1 << 20))
        if not chunk:
            raise Fail(1, "unexpected end of input")
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)


class Limited(io.RawIOBase):
    def __init__(self, remaining):
        self.remaining = remaining

    def readable(self):
        return True

    def readinto(self, buffer):
        if self.remaining <= 0:
            return 0
        chunk = os.read(0, min(len(buffer), self.remaining))
        buffer[: len(chunk)] = chunk
        self.remaining -= len(chunk)
        return len(chunk)


def open_file(root, path, flags, mode=0):
    parts = parts_of(path)
    dir_fd = open_dir(root, parts[:-1], create=bool(flags & os.O_CREAT))
    try:
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=dir_fd)
    finally:
        os.close(dir_fd)


def digest(fd):
    sha, size = hashlib.sha256(), 0
    while True:
        chunk = os.read(fd, 1 << 20)
        if not chunk:
            return size, sha.hexdigest()
        sha.update(chunk)
        size += len(chunk)


def op_read(root, path, limit):
    fd = open_file(root, path, os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            raise Fail(6, "is a directory")
        if not stat.S_ISREG(info.st_mode):
            raise Fail(4, "not a regular file")
        if info.st_size > int(limit):
            raise Fail(5, "file too large")
        os.set_blocking(fd, True)
        out = sys.stdout.buffer
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            out.write(chunk)
        out.flush()
    finally:
        os.close(fd)


def op_write(root, path, length):
    data = read_exact(int(length))
    try:
        fd = open_file(root, path, os.O_WRONLY | os.O_CREAT, 0o644)
    except IsADirectoryError:
        raise Fail(6, "is a directory")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Fail(4, "not a regular file")
        os.set_blocking(fd, True)
        os.ftruncate(fd, 0)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)
    json.dump({"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}, sys.stdout)


def op_extract(root, length):
    if root != "/workspace":
        raise Fail(4, "invalid root")
    count = 0
    with tarfile.open(fileobj=io.BufferedReader(Limited(int(length))), mode="r|") as archive:
        for member in archive:
            archive.extract(member, root, filter="data")
            count += 1
    json.dump({"members": count}, sys.stdout)


def op_tree(root, limit):
    limit = int(limit)
    entries, truncated = [], False
    stack = [""]
    while stack and not truncated:
        prefix = stack.pop()
        with os.scandir(os.path.join(root, prefix) if prefix else root) as listing:
            items = sorted(listing, key=lambda e: e.name)
        for entry in items:
            if entry.name == ".git":
                continue
            rel = prefix + "/" + entry.name if prefix else entry.name
            if entry.is_symlink():
                kind, size = "symlink", 0
            elif entry.is_dir(follow_symlinks=False):
                kind, size = "directory", 0
                stack.append(rel)
            elif entry.is_file(follow_symlinks=False):
                kind, size = "file", entry.stat(follow_symlinks=False).st_size
            else:
                kind, size = "other", 0
            if len(entries) >= limit:
                truncated = True
                break
            entries.append({"path": rel, "type": kind, "size": size})
    entries.sort(key=lambda e: e["path"])
    json.dump({"entries": entries, "truncated": truncated}, sys.stdout)


def op_hash(root, *paths):
    result = {}
    for path in paths:
        try:
            fd = open_file(root, path, os.O_RDONLY)
        except FileNotFoundError:
            result[path] = None
            continue
        except OSError:
            result[path] = {"type": "other"}
            continue
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.set_blocking(fd, True)
                size, sha = digest(fd)
                result[path] = {"type": "file", "size": size, "sha256": sha}
            else:
                result[path] = {"type": "other"}
        finally:
            os.close(fd)
    json.dump(result, sys.stdout)


# Processes reparented to PID 1 except the container's keeper (the first `sleep` child of PID 1).
def orphans():
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or name == "1":
            continue
        try:
            with open("/proc/" + name + "/stat") as handle:
                ppid = int(handle.read().rsplit(")", 1)[1].split()[1])
            with open("/proc/" + name + "/cmdline", "rb") as handle:
                command = handle.read()
        except (OSError, ValueError, IndexError):
            continue
        if ppid == 1 and command:
            found.append((int(name), command))
    keepers = [pid for pid, command in found if command.startswith(b"sleep\0")]
    keeper = min(keepers) if keepers else None
    return [pid for pid, _ in found if pid != keeper]


# Kills processes a finished command left behind (detached descendants), keeping the sandbox alive.
def op_cleanup(root):
    import time

    killed = 0
    for _ in range(10):
        targets = orphans()
        if not targets:
            break
        for pid in targets:
            try:
                os.kill(pid, 9)
                killed += 1
            except OSError:
                pass
        time.sleep(0.05)
    json.dump({"killed": killed}, sys.stdout)


OPS = {
    "read": op_read,
    "write": op_write,
    "extract": op_extract,
    "tree": op_tree,
    "hash": op_hash,
    "cleanup": op_cleanup,
}


def main(argv):
    try:
        OPS[argv[0]](*argv[1:])
    except Fail as exc:
        sys.stderr.write(str(exc) + "\n")
        return exc.code
    except FileNotFoundError:
        sys.stderr.write("not found\n")
        return 3
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO, errno.EMLINK):
            sys.stderr.write("refused: symbolic link or special file in the path\n")
            return 4
        if exc.errno == errno.EISDIR:
            sys.stderr.write("is a directory\n")
            return 6
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            sys.stderr.write("no space left in the sandbox\n")
            return 7
        sys.stderr.write(type(exc).__name__ + ": " + str(exc.strerror) + "\n")
        return 1
    except Exception as exc:
        sys.stderr.write(type(exc).__name__ + ": " + str(exc)[:300] + "\n")
        return 1
    return 0


sys.exit(main(sys.argv[1:]))
"""


def helper_argv(operation: str, root: str, *args: str) -> list[str]:
    """The argument vector that runs one helper operation (no shell is involved)."""
    return ["python", "-I", "-S", "-c", HELPER, operation, root, *args]
