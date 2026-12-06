"""Repository sources: snapshot normalization, safe archive extraction, Git URL rules and the SSRF guard, the
clone command and its limits (real subprocesses), and a real shallow clone from a local bare repository."""

from __future__ import annotations

import io
import ipaddress
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from nexus_knowledge.code import sources
from nexus_knowledge.code.snapshot import (
    SnapshotLimits,
    SourceError,
    exclusion_reason,
    manifest_hash,
    pack,
    path_problem,
    read_archive,
    read_directory,
    unpack,
)
from nexus_knowledge.config import Settings
from tests.code_fixtures import make_tar, make_zip

LIMITS = SnapshotLimits(
    max_files=50, max_file_bytes=1024, max_total_bytes=8192, max_extracted_bytes=65536
)
GIT = shutil.which("git")


def test_exclusion_rules() -> None:
    assert exclusion_reason("src/app.py") is None
    assert exclusion_reason(".env.example") is None
    assert exclusion_reason("node_modules/x/index.js") == "excluded_directory"
    assert exclusion_reason("a/.git/config") == "excluded_directory"
    assert exclusion_reason("pkg.egg-info/PKG-INFO") == "excluded_directory"
    assert exclusion_reason("vendor/lib.go") == "excluded_directory"
    assert exclusion_reason(".env") == "likely_secret"
    assert exclusion_reason("config/.env.production") == "likely_secret"
    assert exclusion_reason("keys/server.pem") == "likely_secret"
    assert exclusion_reason("home/id_rsa") == "likely_secret"
    assert exclusion_reason("logo.PNG") == "binary"
    assert exclusion_reason("a//b.py") == "invalid_path"
    assert path_problem("/etc/passwd") is not None
    assert path_problem("C:/x") is not None
    assert path_problem("a\\b") is not None
    assert path_problem("a/../b") is not None
    assert path_problem("a/\x01b") is not None
    assert path_problem("a/b.py") is None


def test_directory_snapshot_skips_links_binaries_and_large_files(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('x')\n")
    (root / "src" / "blob.dat").write_bytes(b"ab\x00cd")
    (root / "big.txt").write_text("x" * 2000)
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / "node_modules" / "x" / "i.js").write_text("1")
    (root / ".env").write_text("SECRET=1\n")
    outside = tmp_path / "outside.txt"
    outside.write_text("host secret\n")
    (root / "link.txt").symlink_to(outside)
    (root / "linked-dir").symlink_to(tmp_path)
    os.mkfifo(root / "pipe")
    snapshot = read_directory(root, LIMITS)
    assert list(snapshot.files) == ["src/app.py"]
    assert snapshot.skipped == {
        "binary": 1,
        "too_large": 1,
        "excluded_directory": 2,
        "likely_secret": 1,
        "link": 2,
        "special_file": 1,
    }
    assert snapshot.content_hash == manifest_hash({"src/app.py": b"print('x')\n"})


def test_snapshot_limits(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    with pytest.raises(SourceError) as empty:
        read_directory(root, LIMITS)
    assert empty.value.code == "empty_repository"
    for index in range(9):
        (root / f"f{index}.txt").write_text("y" * 1000)
    with pytest.raises(SourceError) as total:
        read_directory(root, LIMITS)
    assert total.value.code == "repository_too_large"
    many = SnapshotLimits(
        max_files=3, max_file_bytes=1024, max_total_bytes=10**6, max_extracted_bytes=10**6
    )
    with pytest.raises(SourceError) as count:
        read_directory(root, many)
    assert count.value.code == "too_many_files"


def test_pack_is_deterministic_and_round_trips() -> None:
    snapshot = read_archive(make_zip({"b.py": "b = 1\n", "a/c.py": "c = 2\n"}), LIMITS)
    assert list(snapshot.files) == ["a/c.py", "b.py"]  # common root removed, sorted
    first, second = pack(snapshot), pack(snapshot)
    assert first == second
    assert unpack(first) == snapshot.files
    with tarfile.open(fileobj=io.BytesIO(first), mode="r:gz") as archive:
        members = archive.getmembers()
    assert {(m.name, m.mtime, m.uid, m.mode) for m in members} == {
        ("a/c.py", 0, 0, 0o644),
        ("b.py", 0, 0, 0o644),
    }
    with pytest.raises(SourceError) as broken:
        unpack(b"\x1f\x8bnot really")
    assert broken.value.code == "integrity_error"
    evil = make_tar({"ok.py": "1"}, extra=[_symlink("x", "/etc/passwd")])
    with pytest.raises(SourceError):
        unpack(evil)


def _symlink(name: str, target: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    return info


def _device(name: str) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.CHRTYPE
    return info


@pytest.mark.parametrize(
    ("archive", "code"),
    [
        (make_tar({"/etc/passwd": "x"}), "unsafe_archive"),
        (make_tar({"a/../../escape.py": "x"}), "unsafe_archive"),
        (make_tar({"ok.py": "1"}, extra=[_symlink("link", "/etc/passwd")]), "unsafe_archive"),
        (make_tar({"ok.py": "1"}, extra=[_device("dev/null")]), "unsafe_archive"),
        (make_zip({"../evil.py": "x"}, root=None), "unsafe_archive"),
        (make_zip({"C:/evil.py": "x"}, root=None), "unsafe_archive"),
        (b"just text", "unsupported_archive"),
        (b"PK\x03\x04broken", "invalid_archive"),
        (make_zip({f"f{i}.py": "x" for i in range(120)}), "too_many_files"),
        (make_tar({f"f{i}.py": "x" for i in range(120)}), "too_many_files"),
        (make_tar({f"f{i}.txt": "y" * 1000 for i in range(70)}), "archive_too_large"),
        (make_zip({f"f{i}.txt": "y" * 1000 for i in range(70)}), "archive_too_large"),
    ],
)
def test_unsafe_or_invalid_archives_are_refused(archive: bytes, code: str) -> None:
    with pytest.raises(SourceError) as refused:
        read_archive(archive, LIMITS)
    assert refused.value.code == code


def test_zip_links_and_encryption_are_refused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        info = zipfile.ZipInfo("link")
        info.external_attr = (0o120777) << 16
        archive.writestr(info, "/etc/passwd")
    with pytest.raises(SourceError) as link:
        read_archive(buffer.getvalue(), LIMITS)
    assert link.value.code == "unsafe_archive"
    # zipfile cannot write encrypted entries: set the "encrypted" flag in the central directory instead.
    data = bytearray(make_zip({"secret.py": "x"}, root=None))
    central = data.index(b"PK\x01\x02")
    data[central + 8] |= 0x1
    with pytest.raises(SourceError) as encrypted:
        read_archive(bytes(data), LIMITS)
    assert encrypted.value.code == "encrypted_archive"


def test_archive_filters_without_refusing() -> None:
    files: dict[str, str | bytes] = {
        "src/app.py": "x = 1\n",
        "src/big.txt": "z" * 4000,
        "node_modules/a.js": "1",
        "image.png": b"\x89PNG",
        "dir/": "",
    }
    snapshot = read_archive(make_tar(files), LIMITS)
    assert list(snapshot.files) == ["src/app.py"]
    assert snapshot.skipped == {
        "too_large": 1,
        "excluded_directory": 1,
        "binary": 1,
        "invalid_path": 1,
    }
    zipped = read_archive(make_zip(files, root="repo-1.0"), LIMITS)
    assert list(zipped.files) == ["src/app.py"]


def test_git_url_and_ref_rules() -> None:
    assert (
        sources.validate_git_url(" https://github.com/org/repo.git ")
        == "https://github.com/org/repo.git"
    )
    for url, fragment in [
        ("http://github.com/org/repo", "https://"),
        ("file:///etc", "https://"),
        ("ssh://git@github.com/org/repo", "https://"),
        ("https://user:token@github.com/org/repo", "credentials"),
        ("https://github.com/org/repo?x=1", "query"),
        ("https://github.com", "repository path"),
        ("https://github.com:99999/x", "port"),
        ("https://github.com/org/re po", "spaces"),
    ]:
        with pytest.raises(SourceError) as refused:
            sources.validate_git_url(url)
        assert fragment in refused.value.message
        assert refused.value.code == "repository_url_not_allowed"
    assert sources.validate_git_ref(" main ") == "main"
    assert sources.validate_git_ref("release/1.2") == "release/1.2"
    assert sources.validate_git_ref("") is None
    for ref in ("--upload-pack=x", "a..b", "a b", "x.lock", "a//b", "trailing/", "a;rm"):
        with pytest.raises(SourceError):
            sources.validate_git_ref(ref)


@pytest.mark.parametrize(
    ("address", "private", "loopback", "allowed"),
    [
        ("169.254.169.254", True, True, False),
        ("0.0.0.0", True, True, False),  # noqa: S104 - an address under test, not a bind
        ("224.0.0.1", True, True, False),
        ("240.0.0.1", True, True, False),
        ("fe80::1", True, True, False),
        ("::ffff:169.254.169.254", True, True, False),
        ("127.0.0.1", True, False, False),
        ("127.0.0.1", False, True, True),
        ("::ffff:127.0.0.1", True, False, False),
        ("10.1.2.3", False, False, False),
        ("10.1.2.3", True, False, True),
        ("140.82.112.3", False, False, True),
    ],
)
def test_ssrf_address_rules(address: str, private: bool, loopback: bool, allowed: bool) -> None:
    result = sources.address_allowed(
        ipaddress.ip_address(address), allow_private=private, allow_loopback=loopback
    )
    assert result is allowed


def test_destination_check_resolves_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SourceError) as metadata:
        sources.ensure_destination_allowed(
            "https://169.254.169.254/latest", allow_private=True, allow_loopback=True
        )
    assert metadata.value.code == "repository_url_not_allowed"
    with pytest.raises(SourceError) as local:
        sources.ensure_destination_allowed(
            "https://localhost/repo.git", allow_private=False, allow_loopback=False
        )
    assert local.value.code == "repository_url_not_allowed"
    sources.ensure_destination_allowed(
        "https://localhost/repo.git", allow_private=False, allow_loopback=True
    )

    def unresolvable(*_: object, **__: object) -> list[object]:
        raise sources.socket.gaierror("no such host")

    monkeypatch.setattr(sources.socket, "getaddrinfo", unresolvable)
    with pytest.raises(SourceError) as missing:
        sources.ensure_destination_allowed(
            "https://nowhere.invalid/r", allow_private=False, allow_loopback=False
        )
    assert (missing.value.code, missing.value.retryable) == ("repository_unreachable", True)


def test_clone_command_and_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = sources.build_clone_command(
        "git", "https://example.com/r.git", "main", tmp_path / "c"
    )
    assert command[:3] == ["git", "-c", "protocol.allow=never"]
    for setting in (
        "protocol.https.allow=always",
        "core.hooksPath=/dev/null",
        "http.followRedirects=false",
        "credential.helper=",
    ):
        assert setting in command
    clone = command.index("clone")
    assert command[clone:] == [
        "clone", "--depth", "1", "--no-tags", "--single-branch", "--quiet", "--branch", "main",
        "--", "https://example.com/r.git", str(tmp_path / "c"),
    ]  # fmt: skip
    assert "--branch" not in sources.build_clone_command("git", "https://e.com/r", None, tmp_path)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "do-not-leak")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:3128")
    environment = sources.git_environment(tmp_path)
    assert environment["GIT_TERMINAL_PROMPT"] == "0"
    assert environment["GIT_ALLOW_PROTOCOL"] == "https"
    assert environment["GIT_CONFIG_NOSYSTEM"] == "1"
    assert environment["HOME"] == str(tmp_path)
    assert environment["HTTPS_PROXY"] == "http://proxy:3128"
    assert "AWS_SECRET_ACCESS_KEY" not in environment


def test_run_limited_enforces_timeout_and_size(tmp_path: Path) -> None:
    environment = {"PATH": os.environ["PATH"]}
    done = sources.run_limited(
        [sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr)"],
        env=environment, cwd=tmp_path, timeout=30,
    )  # fmt: skip
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (0, "out", "err")
    with pytest.raises(SourceError) as slow:
        sources.run_limited(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            env=environment,
            cwd=tmp_path,
            timeout=0.5,
        )
    assert slow.value.code == "git_timeout"
    grow = "import time\nwith open('blob', 'wb') as f:\n    f.write(b'x' * 200000)\n    f.flush()\n    time.sleep(30)\n"
    with pytest.raises(SourceError) as large:
        sources.run_limited(
            [sys.executable, "-c", grow], env=environment, cwd=tmp_path, timeout=20,
            watch=tmp_path, max_bytes=100_000,
        )  # fmt: skip
    assert large.value.code == "repository_too_large"
    assert sources.directory_size(tmp_path / "missing") == 0


def test_git_failures_are_classified() -> None:
    transient = sources.classify_git_failure(
        "Cloning...\nfatal: unable to access: Could not resolve host: x\n"
    )
    assert (transient.code, transient.retryable) == ("repository_unreachable", True)
    permanent = sources.classify_git_failure("fatal: repository 'https://x/y' not found\n")
    assert (permanent.code, permanent.retryable) == ("git_clone_failed", False)
    assert "not found" in permanent.message
    assert sources.classify_git_failure("").message.endswith("git exited with an error")


def _bare_repository(tmp_path: Path, files: dict[str, str], branch: str = "main") -> Path:
    assert GIT is not None
    work = tmp_path / "work"
    work.mkdir()
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for path, content in files.items():
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text(content)
    commands = [
        [GIT, "init", "-q", "-b", branch],
        [GIT, "add", "."],
        [GIT, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-q", "-m", "init"],
    ]
    bare = tmp_path / "remote.git"
    commands.append([GIT, "clone", "-q", "--bare", str(work), str(bare)])
    for command in commands:
        subprocess.run(command, cwd=work, check=True, env=environment)  # noqa: S603
    return bare


def _allow_everything(*_: object, **__: object) -> None:
    """Replaces the SSRF check when a test serves the "remote" from the local file system."""


def local_https_runner(bare: Path) -> object:
    """Runs the real clone command with the HTTPS URL replaced by a local bare repository (tests only)."""
    real = sources.run_limited

    def run(command: list[str], **kwargs: object) -> sources.RunResult:
        if "clone" in command:
            separator = command.index("--")
            command = [
                *command[:1], "-c", "protocol.file.allow=always", *command[1:separator + 1],
                bare.as_uri(), *command[separator + 2:],
            ]  # fmt: skip
            kwargs["env"] = {**kwargs["env"], "GIT_ALLOW_PROTOCOL": "file"}  # type: ignore[dict-item]
        return real(command, **kwargs)  # type: ignore[arg-type]

    return run


@pytest.mark.skipif(GIT is None, reason="git is not installed")
def test_shallow_clone_with_the_real_git_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = _bare_repository(
        tmp_path, {"app.py": "print('hi')\n", ".git-keep": ""}, branch="release"
    )
    monkeypatch.setattr(sources, "run_limited", local_https_runner(bare))
    monkeypatch.setattr(sources, "ensure_destination_allowed", _allow_everything)
    settings = Settings(environment="test")
    workdir = tmp_path / "clone"
    workdir.mkdir()
    checkout, commit = sources.clone_repository(
        "https://git.example.com/r.git", "release", workdir, settings
    )
    assert (checkout / "app.py").read_text() == "print('hi')\n"
    assert commit is not None
    assert len(commit) == 40
    # Hooks are disabled and the clone is shallow.
    assert (checkout / ".git" / "shallow").exists()
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(SourceError) as missing_branch:
        sources.clone_repository("https://git.example.com/r.git", "nope", other, settings)
    assert missing_branch.value.code == "git_clone_failed"


def test_sample_directory(tmp_path: Path) -> None:
    (tmp_path / "banking-api").mkdir()
    settings = Settings(environment="test", code_examples_dir=str(tmp_path))
    assert sources.sample_directory(settings, "banking-api") == (tmp_path / "banking-api").resolve()
    for name in ("../etc", "missing", "Bad_Name", "a/b"):
        with pytest.raises(SourceError) as unknown:
            sources.sample_directory(settings, name)
        assert unknown.value.code == "unknown_sample"
