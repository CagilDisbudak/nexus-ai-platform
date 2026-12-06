"""The bundled sample repository (`examples/banking-api`, DEMO-001) runs its real test suite and scan in a sandbox."""

from __future__ import annotations

import io
import tarfile

import pytest

from tests.conftest import REPO_ROOT, Env, Tenant, ready_sandbox, run

pytestmark = pytest.mark.anyio
SAMPLE = REPO_ROOT / "examples" / "banking-api"
_SKIPPED_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".venv", ".mypy_cache"}


def _sample_archive() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(SAMPLE.rglob("*")):
            relative = path.relative_to(SAMPLE)
            if not path.is_file() or path.is_symlink() or _SKIPPED_PARTS & set(relative.parts):
                continue
            if path.suffix in {".pyc", ".sqlite3"}:
                continue
            archive.add(path, arcname=relative.as_posix(), recursive=False)
    return buffer.getvalue()


@pytest.mark.skipif(
    not (SAMPLE / "pytest.ini").exists(), reason="examples/banking-api is not present"
)
async def test_sample_repository_tests_pass_and_scan_is_clean(env: Env, tenant: Tenant) -> None:
    repository_id = env.knowledge.add(_sample_archive())
    sandbox = await ready_sandbox(env, tenant, repository_id=repository_id)

    tests = (await run(env, tenant, sandbox["id"], "tests")).json()
    results = tests["results"]
    assert tests["exit_code"] == 0, tests["stdout"][-3000:]
    assert results["failed"] == 0
    assert results["errors"] == 0
    assert results["passed"] == results["total"] - results["skipped"]
    assert results["passed"] >= 50

    scan = (await run(env, tenant, sandbox["id"], "security_scan")).json()
    assert scan["results"]["total"] == 0, scan["results"]["findings"]
    assert scan["exit_code"] == 0

    diff = (await run(env, tenant, sandbox["id"], "diff")).json()
    assert diff["results"]["files_changed"] == 0
