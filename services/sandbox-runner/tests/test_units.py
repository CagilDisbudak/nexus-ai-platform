"""Path and patch validation, snapshot re-packing, report parsers, configuration, schemas, and the knowledge client."""

from __future__ import annotations

import io
import json
import tarfile
import uuid
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from nexus_sandbox import commands
from nexus_sandbox.archive import ArchiveError, repack
from nexus_sandbox.config import ConfigurationError, Settings
from nexus_sandbox.knowledge import VERSION_HEADER, KnowledgeClient
from nexus_sandbox.paths import PathError, patch_paths, workspace_path
from nexus_sandbox.schemas import RunCreate
from nexus_service.errors import ProblemError
from tests.conftest import PROJECT, make_archive

# --- paths ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("app/calc.py", "app/calc.py"),
        ("./app//calc.py", "app/calc.py"),
        ("app/./tests/test_x.py", "app/tests/test_x.py"),
        ("README.md", "README.md"),
    ],
)
def test_workspace_paths_are_normalized(value: str, expected: str) -> None:
    assert workspace_path(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "/etc/passwd",
        "../outside",
        "app/../../etc/passwd",
        "app/..",
        ".git/config",
        "app/.git/hooks/pre-commit",
        "a\x00b",
        "a\nb",
        "a\\b",
        ".",
        "./",
        "x" * 1025,
    ],
)
def test_unsafe_workspace_paths_are_refused(value: str) -> None:
    with pytest.raises(PathError):
        workspace_path(value)


GOOD_PATCH = """diff --git a/app/calc.py b/app/calc.py
index 1111111..2222222 100644
--- a/app/calc.py
+++ b/app/calc.py
@@ -1,3 +1,3 @@
 a
--- not a header, a removed line
+++ not a header, an added line
diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1 @@
+hello
\\ No newline at end of file
diff --git a/old.txt b/renamed.txt
similarity index 100%
rename from old.txt
rename to renamed.txt
"""


def test_patch_paths_follow_git_headers_and_skip_hunk_bodies() -> None:
    assert patch_paths(GOOD_PATCH) == ["app/calc.py", "new.txt", "old.txt", "renamed.txt"]


def test_patch_paths_handle_omitted_hunk_counts_and_malformed_hunks() -> None:
    patch = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n--- a/y.py\n+++ b/y.py\n@@ -1,2 +1,2 @@\ngarbage\n"
    assert patch_paths(patch) == ["x.py", "y.py"]


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ("--- a/../etc/passwd\n+++ b/../etc/passwd\n", "'..'"),
        ("--- a//etc/passwd\n+++ b//etc/passwd\n", "Absolute"),
        ("--- a/.git/config\n+++ b/.git/config\n", ".git"),
        ("diff --git a/x b/.git/hooks/post-checkout\n", ".git"),
        ("rename from ok.txt\nrename to ../../escape.txt\n", "'..'"),
        ('rename from "quoted name"\n', "Quoted"),
        ('--- "a/quoted"\n', "Quoted"),
        ("--- nodirectory\n", "prefix"),
        ("just some text\n", "does not change any file"),
    ],
)
def test_unsafe_patches_are_refused(patch: str, message: str) -> None:
    with pytest.raises(PathError, match=message):
        patch_paths(patch)


# --- snapshots --------------------------------------------------------------------------------------------------


def _members(snapshot_data: bytes) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(fileobj=io.BytesIO(snapshot_data)) as archive:
        return {m.name: m for m in archive.getmembers()}


def test_repack_accepts_regular_files_and_directories() -> None:
    directory = tarfile.TarInfo("docs")
    directory.type = tarfile.DIRTYPE
    executable = tarfile.TarInfo("run.sh")
    executable.mode = 0o755
    archive = make_archive(
        {**PROJECT, "./dotted.txt": "x", ".git/config": "[core]", "pkg/.git/HEAD": "ref"},
        extra=[directory],
    )
    snapshot = repack(io.BytesIO(archive), max_bytes=10_000_000, max_files=100)
    data = snapshot.data.read()
    members = _members(data)
    assert set(members) == {*PROJECT, "dotted.txt", "docs"}
    assert snapshot.files == len(PROJECT) + 1
    assert snapshot.skipped == 2
    assert snapshot.length == len(data)
    assert all(m.uid == 10001 and m.gid == 10001 for m in members.values())
    assert members["docs"].isdir()
    assert members["docs"].mode == 0o755
    assert members["app/calc.py"].mode == 0o644
    snapshot.close()


def test_repack_accepts_uncompressed_tar_and_keeps_executable_bits() -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        info = tarfile.TarInfo("run.sh")
        info.size, info.mode = 3, 0o755
        archive.addfile(info, io.BytesIO(b"ls\n"))
    snapshot = repack(io.BytesIO(buffer.getvalue()), max_bytes=1000, max_files=10)
    assert _members(snapshot.data.read())["run.sh"].mode == 0o755


def _special(name: str, kind: bytes, linkname: str = "") -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.linkname = linkname
    return info


@pytest.mark.parametrize(
    ("extra", "files", "message"),
    [
        ([_special("link", tarfile.SYMTYPE, "/etc/passwd")], {}, "link or special"),
        ([_special("hard", tarfile.LNKTYPE, "README.md")], {"README.md": "x"}, "link or special"),
        ([_special("dev", tarfile.CHRTYPE)], {}, "link or special"),
        ([_special("fifo", tarfile.FIFOTYPE)], {}, "link or special"),
        ([], {"/etc/cron.d/evil": "x"}, "Absolute"),
        ([], {"../escape.txt": "x"}, "'..'"),
        ([], {"a/../../escape.txt": "x"}, "'..'"),
    ],
)
def test_repack_refuses_unsafe_members(
    extra: list[tarfile.TarInfo], files: dict[str, str], message: str
) -> None:
    with pytest.raises(ArchiveError, match=message):
        repack(io.BytesIO(make_archive(files, extra=extra)), max_bytes=10_000, max_files=10)


def test_repack_bounds_size_and_file_count() -> None:
    big = make_archive({"a.bin": b"\0" * 5000})
    with pytest.raises(ArchiveError, match="larger"):
        repack(io.BytesIO(big), max_bytes=4000, max_files=10)
    many = make_archive({f"f{i}.txt": "x" for i in range(5)})
    with pytest.raises(ArchiveError, match="more than 3 files"):
        repack(io.BytesIO(many), max_bytes=10_000, max_files=3)
    # Oversized headers (here a 17 MiB PAX record) stop at the decompressed stream limit.
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
        info = tarfile.TarInfo("small.txt")
        info.pax_headers = {"comment": "a" * (17 * 1024 * 1024)}
        archive.addfile(info, io.BytesIO(b""))
    with pytest.raises(ArchiveError, match="larger"):
        repack(io.BytesIO(buffer.getvalue()), max_bytes=1024, max_files=10)


def test_repack_refuses_garbage() -> None:
    with pytest.raises(ArchiveError, match="not a valid tar"):
        repack(io.BytesIO(b"\x1f\x8bnot really gzip"), max_bytes=1000, max_files=10)
    with pytest.raises(ArchiveError, match="not a valid tar"):
        repack(io.BytesIO(b"plain garbage" * 100), max_bytes=10_000, max_files=10)


# --- report parsers ---------------------------------------------------------------------------------------------

JUNIT = b"""<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" errors="1" failures="1" skipped="1" tests="4" time="1.25">
<testcase classname="tests.test_calc" name="test_ok" time="0.01"/>
<testcase classname="tests.test_calc" name="test_bad" time="0.02"><failure message="assert 4 == 5">trace</failure></testcase>
<testcase classname="tests.test_calc" name="test_skip" time="0"><skipped message="not today"/></testcase>
<testcase classname="tests.test_calc" name="test_err" time="x"><error>boom\x00</error></testcase>
</testsuite></testsuites>"""


def test_parse_junit_counts_and_cases() -> None:
    result = commands.parse_junit(JUNIT.replace(b"\x00", b""))
    assert {k: result[k] for k in ("passed", "failed", "errors", "skipped", "total")} == {
        "passed": 1,
        "failed": 1,
        "errors": 1,
        "skipped": 1,
        "total": 4,
    }
    assert result["duration"] == 1.25
    assert result["cases"][1] == {
        "classname": "tests.test_calc",
        "name": "test_bad",
        "status": "failed",
        "time": 0.02,
        "message": "assert 4 == 5",
    }
    assert result["cases"][3]["status"] == "error"
    assert result["cases"][3]["time"] == 0.0
    assert result["cases_truncated"] is False


def test_parse_junit_single_suite_and_case_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(commands, "MAX_CASES", 1)
    xml = b'<testsuite time="2"><testcase classname="a" name="b"/><testcase classname="a" name="c"/></testsuite>'
    result = commands.parse_junit(xml)
    assert result["passed"] == 2
    assert len(result["cases"]) == 1
    assert result["cases_truncated"] is True
    assert result["duration"] == 2.0


def test_parse_bandit_findings_and_counts() -> None:
    report = {
        "results": [
            {
                "test_id": "B307",
                "test_name": "blacklist",
                "issue_severity": "MEDIUM",
                "issue_confidence": "HIGH",
                "filename": "./app/calc.py",
                "line_number": 9,
                "issue_text": "Use of possibly insecure function - consider using safer ast.literal_eval.",
            },
            {"issue_severity": "weird", "line_number": "x"},
            "not a dict",
        ],
        "errors": [{"filename": "./broken.py", "reason": "syntax error"}, "skip"],
    }
    result = commands.parse_bandit(json.dumps(report).encode())
    assert result["counts"] == {"HIGH": 0, "MEDIUM": 1, "LOW": 0, "UNDEFINED": 1}
    assert result["total"] == 2
    assert result["findings"][0] == {
        "test_id": "B307",
        "test_name": "blacklist",
        "severity": "MEDIUM",
        "confidence": "HIGH",
        "filename": "app/calc.py",
        "line": 9,
        "text": "Use of possibly insecure function - consider using safer ast.literal_eval.",
    }
    assert result["findings"][1]["line"] == 0
    assert result["errors"] == [{"filename": "broken.py", "reason": "syntax error"}]
    with pytest.raises(ValueError, match="not a JSON object"):
        commands.parse_bandit(b"[]")


def test_stat_and_commit_parsers() -> None:
    assert commands.parse_stat(" a | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)\n") == {
        "files_changed": 1,
        "insertions": 1,
        "deletions": 1,
    }
    assert commands.parse_stat(" 3 files changed, 10 insertions(+)") == {
        "files_changed": 3,
        "insertions": 10,
        "deletions": 0,
    }
    assert commands.parse_stat("") == {"files_changed": 0, "insertions": 0, "deletions": 0}
    assert commands.parse_commit("a" * 40 + "\n") == "a" * 40
    assert commands.parse_commit("not a commit") is None


def test_argument_vectors_never_use_a_shell() -> None:
    assert commands.timed(["pytest"], 30) == ["timeout", "-k", "5", "30", "pytest"]
    assert commands.bandit_argv("/tmp/r.json")[-2:] == ["-x", commands.BANDIT_EXCLUDES]  # noqa: S108
    assert commands.git("status")[:5] == [
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsmonitor=false",
    ]
    assert "sh" not in commands.pytest_argv("/tmp/j.xml")  # noqa: S108


# --- configuration and schemas ----------------------------------------------------------------------------------


def test_production_requires_secrets_and_the_socket_proxy() -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings(
            environment="production", docker_host="unix:///var/run/docker.sock", database_url=None
        )
    message = str(caught.value)
    assert "NEXUS_SANDBOX_DATABASE_URL is required" in message
    assert "NEXUS_SANDBOX_SERVICE_TOKEN is required" in message
    assert "socket proxy" in message
    ok = Settings(
        environment="production",
        database_url="postgres://u:p@db/nexus_sandbox",  # type: ignore[arg-type]
        service_token="t" * 40,  # type: ignore[arg-type]
    )
    assert ok.async_database_url == "postgresql+psycopg://u:p@db/nexus_sandbox"
    assert ok.docker_host == "tcp://docker-proxy:2375"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"instance_name": "Bad_Name"}, "INSTANCE_NAME"),
        ({"docker_host": "ftp://x"}, "DOCKER_HOST"),
        ({"default_ttl_seconds": 7200, "max_ttl_seconds": 600}, "DEFAULT_TTL"),
        ({"command_timeout_seconds": 600, "max_command_timeout_seconds": 300}, "COMMAND_TIMEOUT"),
    ],
)
def test_invalid_settings_are_refused(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        Settings(environment="test", **overrides)


def test_database_url_scheme_is_checked() -> None:
    settings = Settings(environment="test", database_url="mysql://x/y")  # type: ignore[arg-type]
    with pytest.raises(ConfigurationError, match="postgresql"):
        _ = settings.async_database_url
    assert "unconfigured" in Settings(environment="test", database_url=None).async_database_url


@pytest.mark.parametrize(
    ("body", "valid"),
    [
        ({"command": "tests"}, True),
        ({"command": "commit", "message": "Add limit endpoint"}, True),
        ({"command": "commit"}, False),
        ({"command": "commit", "message": "   "}, False),
        ({"command": "commit", "message": "two\nlines"}, False),
        ({"command": "commit", "message": "x" * 201}, False),
        ({"command": "tests", "message": "no"}, False),
        ({"command": "rm -rf /"}, False),
        ({"command": "tests", "timeout_seconds": 901}, False),
    ],
)
def test_run_requests_are_validated(body: dict[str, Any], valid: bool) -> None:
    if valid:
        RunCreate.model_validate(body)
    else:
        with pytest.raises(ValidationError):
            RunCreate.model_validate(body)


# --- knowledge client -------------------------------------------------------------------------------------------


def _client(handler: Any, max_bytes: int = 1_000_000) -> KnowledgeClient:
    return KnowledgeClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        base_url="http://knowledge:8000/",
        max_bytes=max_bytes,
    )


@pytest.mark.anyio
async def test_knowledge_client_forwards_the_credential_and_version() -> None:
    seen: list[httpx.Request] = []
    version = uuid.uuid4()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"archive", headers={VERSION_HEADER: str(version)})

    repository_id = uuid.uuid4()
    download = await _client(handler).fetch_archive(
        "secret-token", repository_id=repository_id, version_id=version
    )
    assert download.data.read() == b"archive"
    assert download.size == 7
    assert download.version_id == version
    download.close()
    request = seen[0]
    assert request.url.path == f"/api/v1/knowledge/repositories/{repository_id}/archive"
    assert request.url.params["version_id"] == str(version)
    assert request.headers["authorization"] == "Bearer secret-token"


@pytest.mark.anyio
async def test_knowledge_client_tolerates_a_missing_or_invalid_version_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "version_id" not in request.url.params
        return httpx.Response(200, content=b"x", headers={VERSION_HEADER: "nope"})

    download = await _client(handler).fetch_archive(
        "t", repository_id=uuid.uuid4(), version_id=None
    )
    assert download.version_id is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "body", "expected_status", "expected_code"),
    [
        (404, {"code": "not_found"}, 404, "not_found"),
        (401, {"code": "token_expired", "detail": "Expired."}, 401, "token_expired"),
        (403, {"code": "permission_denied", "detail": "No."}, 403, "permission_denied"),
        (409, {"code": "version_not_ready", "detail": "Wait."}, 409, "version_not_ready"),
        (500, None, 502, "knowledge_error"),
        (400, ["not", "an", "object"], 502, "knowledge_error"),
    ],
)
async def test_knowledge_client_relays_decisions(
    status: int, body: Any, expected_status: int, expected_code: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is None:
            return httpx.Response(status, content=b"<html>oops</html>")
        return httpx.Response(status, json=body)

    with pytest.raises(ProblemError) as caught:
        await _client(handler).fetch_archive("t", repository_id=uuid.uuid4(), version_id=None)
    assert (caught.value.status, caught.value.code) == (expected_status, expected_code)


@pytest.mark.anyio
async def test_knowledge_client_limits_the_download() -> None:
    def declared(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100)

    with pytest.raises(ProblemError) as caught:
        await _client(declared, max_bytes=10).fetch_archive(
            "t", repository_id=uuid.uuid4(), version_id=None
        )
    assert caught.value.status == 413

    async def chunks() -> Any:
        for _ in range(10):
            yield b"y" * 10

    def streamed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    with pytest.raises(ProblemError) as caught:
        await _client(streamed, max_bytes=50).fetch_archive(
            "t", repository_id=uuid.uuid4(), version_id=None
        )
    assert caught.value.code == "snapshot_too_large"


@pytest.mark.anyio
async def test_knowledge_client_reports_an_unreachable_engine() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProblemError) as caught:
        await _client(handler).fetch_archive("t", repository_id=uuid.uuid4(), version_id=None)
    assert (caught.value.status, caught.value.code) == (503, "knowledge_unavailable")
