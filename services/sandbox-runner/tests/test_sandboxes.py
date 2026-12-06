"""Sandboxes through the HTTP API with a real Docker Engine: isolation, files, patches, commands, tenancy, audit."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select

from nexus_sandbox.models import FileChange, Sandbox
from tests.conftest import (
    PROJECT,
    Env,
    Tenant,
    create,
    environment,
    make_archive,
    make_settings,
    make_tenant,
    put_file,
    ready_sandbox,
    run,
)

pytestmark = pytest.mark.anyio


async def _container_id(env: Env, sandbox_id: str) -> str:
    async with env.rt.sessions() as session:
        sandbox = await session.get(Sandbox, uuid.UUID(sandbox_id))
        assert sandbox is not None
        assert sandbox.container_id
        return sandbox.container_id


async def _sh(env: Env, container_id: str, *argv: str) -> tuple[int | None, str, str]:
    result = await env.rt.backend.exec(container_id, list(argv), timeout=60, max_output=65_536)
    return result.exit_code, result.text(), result.text("stderr")


# --- creation and isolation -------------------------------------------------------------------------------------


async def test_create_fetches_the_snapshot_with_the_callers_credential(
    env: Env, tenant: Tenant
) -> None:
    sandbox = await ready_sandbox(env, tenant, ttl_seconds=600)
    assert sandbox["repository_id"] == str(env.repository_id)
    assert sandbox["version_id"] == str(env.knowledge.versions[env.repository_id])
    assert sandbox["image"] == env.rt.settings.sandbox_image
    assert sandbox["limits"]["network"] == "none"
    assert len(sandbox["base_commit"]) == 40
    assert sandbox["created_by"] == str(tenant.user_id)
    request = env.knowledge.requests[-1]
    assert request.headers["authorization"] == f"Bearer {tenant.token}"
    assert "version_id" not in request.url.params

    tree = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/tree", headers=tenant.headers)
    ).json()
    files = {e["path"] for e in tree["entries"] if e["type"] == "file"}
    assert files == set(PROJECT)
    assert tree["truncated"] is False
    assert not any(e["path"].startswith(".git") for e in tree["entries"])

    explicit = uuid.uuid4()
    pinned = await ready_sandbox(env, tenant, version_id=explicit)
    assert pinned["version_id"] == str(explicit)
    assert env.knowledge.requests[-1].url.params["version_id"] == str(explicit)


async def test_isolation_properties_are_applied(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    container_id = await _container_id(env, sandbox["id"])
    info = await env.rt.backend.inspect(container_id)
    host = info["HostConfig"]
    settings = env.rt.settings
    assert info["Config"]["User"] == "10001:10001"
    assert host["ReadonlyRootfs"] is True
    assert host["NetworkMode"] == "none"
    assert host["CapDrop"] == ["ALL"]
    assert not host.get("CapAdd")
    assert host["Privileged"] is False
    assert "no-new-privileges:true" in host["SecurityOpt"]
    assert host["PidsLimit"] == settings.pids_limit
    assert host["Memory"] == settings.memory_limit_mb * 1024 * 1024
    assert host["MemorySwap"] == host["Memory"]
    assert host["NanoCpus"] == int(settings.cpu_limit * 1_000_000_000)
    assert not host.get("Binds")
    assert info["Mounts"] == []
    assert set(host["Tmpfs"]) == {"/workspace", "/tmp"}  # noqa: S108
    assert host["AutoRemove"] is False
    labels = info["Config"]["Labels"]
    assert labels["nexus.sandbox"] == "1"
    assert labels["nexus.sandbox.id"] == sandbox["id"]
    assert labels["nexus.workspace"] == str(tenant.workspace_id)
    assert labels["nexus.sandbox.instance"] == settings.instance_name
    environment_names = {e.split("=", 1)[0] for e in info["Config"]["Env"]}
    assert not any(name.startswith("NEXUS_") for name in environment_names)

    assert await _sh(env, container_id, "id", "-u") == (0, "10001\n", "")
    assert (await _sh(env, container_id, "id", "-g"))[1] == "10001\n"
    for target in ("/etc/nexus-escape", "/nexus-escape", "/usr/local/lib/escape"):
        code, _, err = await _sh(env, container_id, "touch", target)
        assert code != 0
        assert "Read-only file system" in err
    assert (await _sh(env, container_id, "touch", "/workspace/ok", "/tmp/ok"))[0] == 0  # noqa: S108
    # Only the loopback interface is up and there is no route (kernels may list inactive tunnel devices).
    code, out, _ = await _sh(
        env,
        container_id,
        "python",
        "-I",
        "-c",
        "import os; d = '/sys/class/net'; print(' '.join(sorted(n for n in os.listdir(d) "
        "if os.path.isdir(f'{d}/{n}') and int(open(f'{d}/{n}/flags').read(), 16) & 1)))",
    )
    assert (code, out.split()) == (0, ["lo"])
    routes = (await _sh(env, container_id, "cat", "/proc/net/route"))[1]
    assert len(routes.strip().splitlines()) == 1  # header only
    code, _, err = await _sh(
        env,
        container_id,
        "python",
        "-I",
        "-c",
        "import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)",
    )
    assert code != 0
    assert "unreachable" in err.lower()
    status = (await _sh(env, container_id, "cat", "/proc/self/status"))[1]
    fields = dict(line.split(":\t", 1) for line in status.splitlines() if ":\t" in line)
    assert fields["NoNewPrivs"].strip() == "1"
    assert int(fields["CapEff"], 16) == 0
    assert int(fields["CapBnd"], 16) == 0
    assert (await _sh(env, container_id, "test", "-e", "/var/run/docker.sock"))[0] != 0
    mounts = (await _sh(env, container_id, "cat", "/proc/self/mounts"))[1]
    workspace_mount = next(line for line in mounts.splitlines() if " /workspace " in line)
    assert "noexec" in workspace_mount
    assert "nosuid" in workspace_mount
    # The memory limit is enforced: allocating more than the limit kills the process.
    code, _, _ = await _sh(
        env, container_id, "python", "-I", "-c", "b = bytearray(400 * 1024 * 1024); print(len(b))"
    )
    assert code == 137


async def test_create_is_idempotent_per_execution(env: Env, tenant: Tenant) -> None:
    execution_id = uuid.uuid4()
    first = await create(env, tenant, execution_id=execution_id)
    assert first.status_code == 201, first.text
    again = await create(env, tenant, execution_id=execution_id)
    assert again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    assert len(env.knowledge.requests) == 1  # the snapshot is not fetched again

    other_repository = env.knowledge.add(make_archive({"x.py": "x = 1\n"}))
    conflict = await create(env, tenant, other_repository, execution_id=execution_id)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "sandbox_conflict"

    listed = await env.client.get(
        "/api/v1/sandboxes",
        params={"workspace_id": str(tenant.workspace_id), "execution_id": str(execution_id)},
        headers=tenant.headers,
    )
    assert [s["id"] for s in listed.json()] == [first.json()["id"]]

    deleted = await env.client.delete(
        f"/api/v1/sandboxes/{first.json()['id']}", headers=tenant.headers
    )
    assert deleted.status_code == 204
    replacement = await create(env, tenant, execution_id=execution_id)
    assert replacement.status_code == 201
    assert replacement.json()["id"] != first.json()["id"]


async def test_creation_errors(env: Env, tenant: Tenant) -> None:
    missing = await create(env, tenant, uuid.uuid4())
    assert missing.status_code == 404

    link = make_archive(PROJECT)
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("evil")
        info.type, info.linkname = tarfile.SYMTYPE, "/etc/shadow"
        archive.addfile(info)
    hostile = env.knowledge.add(buffer.getvalue())
    refused = await create(env, tenant, hostile)
    assert refused.status_code == 422
    assert refused.json()["code"] == "invalid_snapshot"
    assert env.knowledge.add(link)

    too_long = await create(env, tenant, ttl_seconds=env.rt.settings.max_ttl_seconds + 1)
    assert too_long.status_code == 400

    env.knowledge.status = 503
    upstream = await create(env, tenant)
    assert (upstream.status_code, upstream.json()["code"]) == (502, "knowledge_error")
    env.knowledge.status = None

    async with env.rt.sessions() as session:
        assert list(await session.scalars(select(Sandbox))) == []


async def test_missing_image_fails_the_sandbox(settings: Any, docker_client: Any) -> None:
    broken = make_settings(
        docker_host=settings.docker_host, sandbox_image="nexus/sandbox-does-not-exist:none"
    )
    async with environment(broken, docker_client) as env:
        tenant = make_tenant(env)
        response = await create(env, tenant)
        assert response.status_code == 503
        sandbox_id = response.json()["sandbox_id"]
        detail = await env.client.get(f"/api/v1/sandboxes/{sandbox_id}", headers=tenant.headers)
        assert detail.json()["status"] == "failed"
        assert "not available" in detail.json()["error"]
        actions = [(e["action"], e["outcome"]) for e in await env.audit_events()]
        assert ("sandbox.created", "failure") in actions


async def test_snapshot_that_does_not_fit_fails_setup(settings: Any, docker_client: Any) -> None:
    small = make_settings(docker_host=settings.docker_host, workspace_size_mb=16)
    async with environment(small, docker_client) as env:
        tenant = make_tenant(env)
        import os

        large = env.knowledge.add(make_archive({"blob.bin": os.urandom(24 * 1024 * 1024)}))
        response = await create(env, tenant, large)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "sandbox_setup_failed"
        assert "does not fit" in response.json()["detail"]
        containers = env.docker.containers.list(
            all=True, filters={"label": f"nexus.sandbox.id={response.json()['sandbox_id']}"}
        )
        assert containers == []


# --- files ------------------------------------------------------------------------------------------------------


async def test_read_and_write_files(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    base = f"/api/v1/sandboxes/{sandbox['id']}"
    read = await env.client.get(
        f"{base}/files", params={"path": "app/calc.py"}, headers=tenant.headers
    )
    assert read.status_code == 200
    assert read.json()["content"] == PROJECT["app/calc.py"]
    assert read.json()["size"] == len(PROJECT["app/calc.py"].encode())

    content = "VALUE = 'Grüße'\n"
    written = await put_file(env, tenant, sandbox["id"], "app/new/deep/module.py", content)
    assert written.status_code == 200, written.text
    import hashlib

    assert written.json() == {
        "path": "app/new/deep/module.py",
        "operation": "write",
        "size": len(content.encode()),
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
    }
    again = await env.client.get(
        f"{base}/files", params={"path": "./app/new/deep/module.py"}, headers=tenant.headers
    )
    assert again.json()["content"] == content
    replaced = await put_file(env, tenant, sandbox["id"], "app/new/deep/module.py", "x = 1\n")
    assert replaced.json()["size"] == 6

    assert (
        await env.client.get(f"{base}/files", params={"path": "nope.py"}, headers=tenant.headers)
    ).status_code == 404
    assert (
        await env.client.get(f"{base}/files", params={"path": "app"}, headers=tenant.headers)
    ).json()["code"] == "is_directory"
    assert (await put_file(env, tenant, sandbox["id"], "app", "x")).json()["code"] == "is_directory"
    too_big = await put_file(env, tenant, sandbox["id"], "big.txt", "x" * (1_048_576 + 1))
    assert too_big.status_code == 413

    async with env.rt.sessions() as session:
        changes = list(await session.scalars(select(FileChange).order_by(FileChange.created_at)))
    assert [(c.operation, c.path, c.size) for c in changes] == [
        ("write", "app/new/deep/module.py", len(content.encode())),
        ("write", "app/new/deep/module.py", 6),
    ]
    events = await env.audit_events()
    written_events = [e for e in events if e["action"] == "sandbox.file_written"]
    assert written_events[0]["metadata"] == {
        "path": "app/new/deep/module.py",
        "size": len(content.encode()),
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
    }
    assert all("Grüße" not in str(e) for e in events)


async def test_binary_and_oversized_files_are_not_returned_as_text(
    env: Env, tenant: Tenant
) -> None:
    sandbox = await ready_sandbox(env, tenant)
    container_id = await _container_id(env, sandbox["id"])
    await _sh(
        env, container_id, "python", "-I", "-c", "open('bin.dat','wb').write(bytes(range(256)))"
    )
    await _sh(env, container_id, "python", "-I", "-c", "open('huge.txt','w').write('x' * 1048577)")
    base = f"/api/v1/sandboxes/{sandbox['id']}/files"
    binary = await env.client.get(base, params={"path": "bin.dat"}, headers=tenant.headers)
    assert (binary.status_code, binary.json()["code"]) == (422, "binary_file")
    huge = await env.client.get(base, params={"path": "huge.txt"}, headers=tenant.headers)
    assert (huge.status_code, huge.json()["code"]) == (413, "file_too_large")


@pytest.mark.parametrize(
    "path",
    ["../etc/passwd", "/etc/passwd", "app/../../etc/passwd", ".git/config", "a\\b", "app/.git/x"],
)
async def test_path_traversal_is_refused(env: Env, tenant: Tenant, path: str) -> None:
    sandbox = await ready_sandbox(env, tenant)
    base = f"/api/v1/sandboxes/{sandbox['id']}/files"
    read = await env.client.get(base, params={"path": path}, headers=tenant.headers)
    assert (read.status_code, read.json()["code"]) == (400, "invalid_path")
    write = await put_file(env, tenant, sandbox["id"], path, "x")
    assert (write.status_code, write.json()["code"]) == (400, "invalid_path")


async def test_symbolic_links_are_never_followed(env: Env, tenant: Tenant) -> None:
    """Code running in the sandbox may plant links; reads and writes through them are refused."""
    sandbox = await ready_sandbox(env, tenant)
    container_id = await _container_id(env, sandbox["id"])
    await _sh(env, container_id, "ln", "-s", "/etc", "/workspace/etc-link")
    await _sh(env, container_id, "ln", "-s", "/etc/passwd", "/workspace/passwd-link")
    await _sh(env, container_id, "mkfifo", "/workspace/pipe")
    base = f"/api/v1/sandboxes/{sandbox['id']}/files"
    for path in ("etc-link/passwd", "passwd-link", "pipe"):
        read = await env.client.get(base, params={"path": path}, headers=tenant.headers)
        assert (read.status_code, read.json()["code"]) == (400, "path_refused"), path
    for path in ("etc-link/evil", "passwd-link", "pipe"):
        write = await put_file(env, tenant, sandbox["id"], path, "x")
        assert (write.status_code, write.json()["code"]) == (400, "path_refused"), path
    tree = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/tree", headers=tenant.headers)
    ).json()
    kinds = {e["path"]: e["type"] for e in tree["entries"]}
    assert kinds["etc-link"] == "symlink"
    assert kinds["pipe"] == "other"
    assert not any(p.startswith("etc-link/") for p in kinds)


# --- patches ----------------------------------------------------------------------------------------------------

PATCH = """diff --git a/app/calc.py b/app/calc.py
--- a/app/calc.py
+++ b/app/calc.py
@@ -2,5 +2,5 @@


 def add(a: int, b: int) -> int:
-    return a + b
+    return int(a) + int(b)

diff --git a/app/limits.py b/app/limits.py
new file mode 100644
--- /dev/null
+++ b/app/limits.py
@@ -0,0 +1,2 @@
+MAX_DAILY_LIMIT = 10_000
+MIN_DAILY_LIMIT = 0
diff --git a/README.md b/README.md
deleted file mode 100644
--- a/README.md
+++ /dev/null
@@ -1 +0,0 @@
-# Synthetic project
"""


async def test_patch_apply_success_and_diff(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    applied = await env.client.post(
        f"/api/v1/sandboxes/{sandbox['id']}/patch", json={"patch": PATCH}, headers=tenant.headers
    )
    assert applied.status_code == 200, applied.text
    files = {f["path"]: f for f in applied.json()["files"]}
    assert set(files) == {"app/calc.py", "app/limits.py", "README.md"}
    assert files["README.md"]["size"] is None
    assert files["app/limits.py"]["size"] == len("MAX_DAILY_LIMIT = 10_000\nMIN_DAILY_LIMIT = 0\n")

    diff = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/diff", headers=tenant.headers)
    assert diff.status_code == 200
    body = diff.json()
    assert body["base_commit"] == sandbox["base_commit"]
    assert "+    return int(a) + int(b)" in body["diff"]
    assert "+++ b/app/limits.py" in body["diff"]
    assert "deleted file mode" in body["diff"]
    assert (body["files_changed"], body["insertions"], body["deletions"]) == (3, 3, 2)
    assert body["truncated"] is False
    # The diff round-trips: it applies to the base snapshot in a fresh sandbox.
    fresh = await ready_sandbox(env, tenant)
    replay = await env.client.post(
        f"/api/v1/sandboxes/{fresh['id']}/patch",
        json={"patch": body["diff"]},
        headers=tenant.headers,
    )
    assert replay.status_code == 200, replay.text

    events = [e for e in await env.audit_events() if e["action"] == "sandbox.patch_applied"]
    assert events[0]["metadata"]["paths"] == ["app/calc.py", "app/limits.py", "README.md"]
    assert "MAX_DAILY_LIMIT" not in str(events)


async def test_patch_that_does_not_apply_is_rejected(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    stale = PATCH.replace("-    return a + b", "-    return a - b")
    rejected = await env.client.post(
        f"/api/v1/sandboxes/{sandbox['id']}/patch", json={"patch": stale}, headers=tenant.headers
    )
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "patch_rejected"
    assert "patch does not apply" in rejected.json()["detail"]
    # Nothing was applied (the check runs first), so the workspace still equals the base snapshot.
    diff = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/diff", headers=tenant.headers)
    ).json()
    assert diff["diff"] == ""
    assert diff["files_changed"] == 0

    escaping = await env.client.post(
        f"/api/v1/sandboxes/{sandbox['id']}/patch",
        json={"patch": "--- a/../x\n+++ b/../x\n@@ -0,0 +1 @@\n+x\n"},
        headers=tenant.headers,
    )
    assert (escaping.status_code, escaping.json()["code"]) == (400, "invalid_patch")
    too_big = await env.client.post(
        f"/api/v1/sandboxes/{sandbox['id']}/patch",
        json={"patch": "x" * (1_048_576 + 1)},
        headers=tenant.headers,
    )
    assert too_big.status_code == 413
    surrogate = await env.client.post(
        f"/api/v1/sandboxes/{sandbox['id']}/patch",
        content=b'{"patch": "--- a/x\\n\\ud800"}',
        headers={**tenant.headers, "content-type": "application/json"},
    )
    assert surrogate.status_code == 400  # lone surrogates never reach git
    bad_text = await env.client.put(
        f"/api/v1/sandboxes/{sandbox['id']}/files",
        content=b'{"path": "a.txt", "content": "\\udfff"}',
        headers={**tenant.headers, "content-type": "application/json"},
    )
    assert bad_text.status_code == 400
    actions = [(e["action"], e["outcome"]) for e in await env.audit_events()]
    assert ("sandbox.patch_rejected", "failure") in actions


# --- commands ---------------------------------------------------------------------------------------------------


async def test_tests_command_parses_junit(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    response = await run(env, tenant, sandbox["id"], "tests")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["command"] == "tests"
    assert body["exit_code"] == 1
    assert body["timed_out"] is False
    assert body["duration_ms"] > 0
    results = body["results"]
    assert (results["passed"], results["failed"], results["errors"], results["total"]) == (
        2,
        1,
        0,
        3,
    )
    statuses = {c["name"]: c["status"] for c in results["cases"]}
    assert statuses == {
        "test_add_passes": "passed",
        "test_add_fails": "failed",
        "test_nested_passes": "passed",
    }
    failed = next(c for c in results["cases"] if c["status"] == "failed")
    assert "two plus two" in failed["message"]
    assert "1 failed, 2 passed" in body["stdout"]
    # Running tests leaves no byte-code or cache files in the diff.
    diff = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/diff", headers=tenant.headers)
    ).json()
    assert diff["files_changed"] == 0

    runs = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/runs", headers=tenant.headers)
    assert [r["id"] for r in runs.json()] == [body["id"]]
    event = next(e for e in await env.audit_events() if e["action"] == "sandbox.command_run")
    assert event["metadata"]["command"] == "tests"
    assert event["metadata"]["failed"] == 1
    assert "stdout" not in event["metadata"]


async def test_security_scan_reports_findings_outside_test_code(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    await put_file(
        env,
        tenant,
        sandbox["id"],
        "app/deep/tests/test_more.py",
        "import subprocess\nsubprocess.call('ls', shell=True)\nassert True\n",
    )
    await put_file(env, tenant, sandbox["id"], "app/helper_test.py", "assert eval('1')\n")
    response = await run(env, tenant, sandbox["id"], "security_scan")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["exit_code"] == 1  # Bandit exits 1 when it finds issues
    results = body["results"]
    assert [(f["test_id"], f["filename"], f["line"]) for f in results["findings"]] == [
        ("B307", "app/calc.py", 9)
    ]
    assert results["counts"]["MEDIUM"] == 1
    assert results["total"] == 1
    assert body["args"]["excluded"].startswith("./tests/*")


async def test_diff_and_commit_commands(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    await put_file(env, tenant, sandbox["id"], "app/limits.py", "MAX = 5\n")
    diff = await run(env, tenant, sandbox["id"], "diff")
    assert diff.status_code == 201, diff.text
    assert "+MAX = 5" in diff.json()["stdout"]
    assert diff.json()["results"]["files_changed"] == 1

    commit = await run(env, tenant, sandbox["id"], "commit", message="Add daily limit constants")
    assert commit.status_code == 201, commit.text
    results = commit.json()["results"]
    assert results["committed"] is True
    assert len(results["commit"]) == 40
    assert results["commit"] != sandbox["base_commit"]
    # The diff still compares against the base snapshot after committing.
    after = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}/diff", headers=tenant.headers)
    ).json()
    assert "+MAX = 5" in after["diff"]
    nothing = await run(env, tenant, sandbox["id"], "commit", message="Nothing new")
    assert nothing.json()["exit_code"] == 1
    assert nothing.json()["results"]["committed"] is False
    bad = await run(env, tenant, sandbox["id"], "commit", message="line one\nline two")
    assert bad.status_code == 400
    assert (await run(env, tenant, sandbox["id"], "rm")).status_code == 400


async def test_output_is_truncated(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    await put_file(
        env,
        tenant,
        sandbox["id"],
        "tests/test_noisy.py",
        "def test_noisy():\n    print('n' * 100000)\n    assert False\n",
    )
    body = (await run(env, tenant, sandbox["id"], "tests")).json()
    limit = env.rt.settings.max_output_bytes
    assert body["stdout_truncated"] is True
    assert len(body["stdout"].encode()) == limit
    assert body["results"]["failed"] == 2  # the report is read from its file, not from the output


async def test_command_timeout_kills_the_command(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    await put_file(
        env,
        tenant,
        sandbox["id"],
        "tests/test_slow.py",
        "import time\n\ndef test_slow():\n    time.sleep(120)\n",
    )
    response = await run(env, tenant, sandbox["id"], "tests", timeout_seconds=3)
    body = response.json()
    assert response.status_code == 201
    assert body["timed_out"] is True
    assert body["exit_code"] in (124, 137)
    assert body["duration_ms"] < 15_000
    container_id = await _container_id(env, sandbox["id"])
    code, out, _ = await _sh(env, container_id, "ps", "-eo", "comm")
    if code == 0:  # procps is not in the slim image; fall back to /proc below
        assert "pytest" not in out
    processes = (
        await _sh(env, container_id, "sh", "-c", "cat /proc/[0-9]*/cmdline | tr '\\0' ' '")
    )[1]
    assert "pytest" not in processes
    detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "ready"
    event = [e for e in await env.audit_events() if e["action"] == "sandbox.command_run"][-1]
    assert (event["outcome"], event["metadata"]["timed_out"]) == ("failure", True)


async def test_detached_descendants_are_killed_after_a_run(env: Env, tenant: Tenant) -> None:
    """A child in its own session survives `timeout`; the runner kills such leftovers after every run."""
    sandbox = await ready_sandbox(env, tenant)
    await put_file(
        env,
        tenant,
        sandbox["id"],
        "tests/test_detach.py",
        "import subprocess, time\n\ndef test_detach():\n"
        "    subprocess.Popen(['sleep', '600'], start_new_session=True)\n    time.sleep(600)\n",
    )
    body = (await run(env, tenant, sandbox["id"], "tests", timeout_seconds=2)).json()
    assert body["timed_out"] is True
    assert body["exit_code"] in (124, 137)
    assert body["args"]["killed_leftover_processes"] >= 1
    container_id = await _container_id(env, sandbox["id"])
    processes = (
        await _sh(env, container_id, "sh", "-c", "cat /proc/[0-9]*/cmdline | tr '\\0' ' '")
    )[1]
    assert "sleep 600" not in processes
    assert "sleep" in processes  # the container's own keeper process is untouched
    detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "ready"
    assert (await run(env, tenant, sandbox["id"], "diff")).status_code == 201


async def test_the_runner_deadline_destroys_an_unresponsive_sandbox(
    env: Env, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If a command outlives even the in-container `timeout`, the runner gives up and destroys the sandbox."""
    from nexus_sandbox import services

    sandbox = await ready_sandbox(env, tenant)
    await put_file(
        env,
        tenant,
        sandbox["id"],
        "tests/test_slow.py",
        "import time\n\ndef test_slow():\n    time.sleep(60)\n",
    )
    monkeypatch.setattr(
        services, "_DEADLINE_GRACE", -2.0
    )  # runner deadline 1 s before `timeout` fires
    body = (await run(env, tenant, sandbox["id"], "tests", timeout_seconds=3)).json()
    assert body["timed_out"] is True
    assert body["exit_code"] is None
    assert body["results"] is None
    detail = (
        await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    ).json()
    assert detail["status"] == "failed"
    assert "deadline" in detail["error"]
    assert (
        env.docker.containers.list(all=True, filters={"label": f"nexus.sandbox.id={sandbox['id']}"})
        == []
    )
    actions = [(e["action"], e["outcome"]) for e in await env.audit_events()]
    assert ("sandbox.failed", "failure") in actions
    assert ("sandbox.command_run", "failure") in actions


async def test_operations_need_a_ready_sandbox(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    base = f"/api/v1/sandboxes/{sandbox['id']}"
    assert (await env.client.delete(base, headers=tenant.headers)).status_code == 204
    assert (await env.client.delete(base, headers=tenant.headers)).status_code == 204
    detail = (await env.client.get(base, headers=tenant.headers)).json()
    assert detail["status"] == "destroyed"
    assert detail["destroyed_at"] is not None
    assert (
        env.docker.containers.list(all=True, filters={"label": f"nexus.sandbox.id={sandbox['id']}"})
        == []
    )
    for response in (
        await run(env, tenant, sandbox["id"], "tests"),
        await put_file(env, tenant, sandbox["id"], "a.txt", "x"),
        await env.client.get(f"{base}/files", params={"path": "README.md"}, headers=tenant.headers),
        await env.client.get(f"{base}/tree", headers=tenant.headers),
        await env.client.get(f"{base}/diff", headers=tenant.headers),
        await env.client.post(f"{base}/patch", json={"patch": PATCH}, headers=tenant.headers),
    ):
        assert (response.status_code, response.json()["code"]) == (409, "sandbox_not_ready")
    actions = [e["action"] for e in await env.audit_events()]
    assert actions.count("sandbox.destroyed") == 1


async def test_a_vanished_container_fails_the_sandbox(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    env.docker.containers.get(await _container_id(env, sandbox["id"])).remove(force=True)
    response = await run(env, tenant, sandbox["id"], "tests")
    assert (response.status_code, response.json()["code"]) == (409, "sandbox_unavailable")
    detail = await env.client.get(f"/api/v1/sandboxes/{sandbox['id']}", headers=tenant.headers)
    assert detail.json()["status"] == "failed"


# --- tenancy and permissions -------------------------------------------------------------------------------------


async def test_permissions_and_tenant_isolation(env: Env, tenant: Tenant) -> None:
    sandbox = await ready_sandbox(env, tenant)
    base = f"/api/v1/sandboxes/{sandbox['id']}"

    reader = make_tenant(env, frozenset({"repository:read"}), like=tenant)
    assert (await env.client.get(base, headers=reader.headers)).status_code == 200
    assert (await env.client.get(f"{base}/runs", headers=reader.headers)).status_code == 200
    assert (
        await env.client.get(f"{base}/files", params={"path": "README.md"}, headers=reader.headers)
    ).status_code == 200
    for response in (
        await create(env, reader),
        await put_file(env, reader, sandbox["id"], "a.txt", "x"),
        await env.client.post(f"{base}/patch", json={"patch": PATCH}, headers=reader.headers),
        await run(env, reader, sandbox["id"], "tests"),
        await env.client.delete(base, headers=reader.headers),
    ):
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied")

    nobody = make_tenant(env, frozenset(), like=tenant)
    assert (await env.client.get(base, headers=nobody.headers)).status_code == 403

    stranger = make_tenant(env)  # another organization and workspace
    neighbour = make_tenant(
        env, like=Tenant(tenant.organization_id, uuid.uuid4(), "", uuid.uuid4())
    )  # same organization, another workspace
    for outsider in (stranger, neighbour):
        for response in (
            await env.client.get(base, headers=outsider.headers),
            await env.client.get(f"{base}/tree", headers=outsider.headers),
            await env.client.get(f"{base}/diff", headers=outsider.headers),
            await put_file(env, outsider, sandbox["id"], "a.txt", "x"),
            await run(env, outsider, sandbox["id"], "tests"),
            await env.client.delete(base, headers=outsider.headers),
        ):
            assert response.status_code == 404, response.text
        listed = await env.client.get(
            "/api/v1/sandboxes",
            params={"workspace_id": str(tenant.workspace_id)},
            headers=outsider.headers,
        )
        assert listed.status_code == 404
        own = await env.client.get(
            "/api/v1/sandboxes",
            params={"workspace_id": str(outsider.workspace_id)},
            headers=outsider.headers,
        )
        assert own.json() == []
        assert (await create(env, outsider, workspace_id=tenant.workspace_id)).status_code == 404

    assert (await env.client.get(base)).status_code == 401
    assert (
        await env.client.get(f"/api/v1/sandboxes/{uuid.uuid4()}", headers=tenant.headers)
    ).status_code == 404
    denied = [e for e in await env.audit_events() if e["action"] == "authorization.denied"]
    assert {e["metadata"]["permission"] for e in denied} == {"sandbox:execute", "repository:read"}


async def test_listing_is_scoped_to_the_workspace(env: Env, tenant: Tenant) -> None:
    first = await ready_sandbox(env, tenant)
    second = await ready_sandbox(env, tenant)
    other = make_tenant(env)
    await ready_sandbox(env, other)
    listed = await env.client.get(
        "/api/v1/sandboxes",
        params={"workspace_id": str(tenant.workspace_id)},
        headers=tenant.headers,
    )
    assert [s["id"] for s in listed.json()] == [second["id"], first["id"]]
