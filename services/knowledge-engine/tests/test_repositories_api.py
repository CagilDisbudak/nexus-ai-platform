"""Repositories API end to end: sources (archive, sample, Git), indexing through the production job, tree,
files, symbols, graphs, impact, search, summary, archive, deduplication and sync, failures and retries,
permissions, cross-tenant isolation (API and Qdrant), deletion and purge."""

from __future__ import annotations

import asyncio
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update

from nexus_knowledge import main as main_module
from nexus_knowledge import worker
from nexus_knowledge.api import repositories as repositories_api
from nexus_knowledge.code import sources
from nexus_knowledge.code.indexing import code_collection
from nexus_knowledge.code.snapshot import manifest_hash, unpack
from nexus_knowledge.embeddings import DeterministicEmbedder
from nexus_knowledge.models import CodeFile, OutboxEvent, RepositoryVersion
from nexus_knowledge.storage import repository_prefix
from nexus_knowledge.vectors import TenantScope
from nexus_testing.service_auth import add_principal
from tests.code_fixtures import ALL_LANGUAGES, PYTHON_REPO, make_tar, make_zip
from tests.conftest import Env, Tenant, make_tenant
from tests.test_code_sources import GIT, _allow_everything, _bare_repository, local_https_runner

pytestmark = pytest.mark.anyio
BASE = "/api/v1/knowledge/repositories"
COLLECTION = code_collection("deterministic", "nexus/deterministic-hashing-v1", 256)
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


async def upload_repository(
    env: Env,
    tenant: Tenant,
    files: dict[str, str],
    *,
    name: str = "mixed",
    archive: bytes | None = None,
) -> dict[str, Any]:
    response = await env.client.post(
        BASE,
        data={"workspace_id": str(tenant.workspace_id), "name": name},
        files={"file": ("repo.zip", archive if archive is not None else make_zip(files))},
        headers=tenant.headers,
    )
    assert response.status_code == 202, response.text
    return dict(response.json())


async def create_json(env: Env, tenant: Tenant, name: str, source: dict[str, Any]) -> Any:
    return await env.client.post(
        BASE,
        json={"workspace_id": str(tenant.workspace_id), "name": name, "source": source},
        headers=tenant.headers,
    )


async def get(env: Env, tenant: Tenant, endpoint: str, /, **params: Any) -> Any:
    return await env.client.get(f"{BASE}{endpoint}", params=params, headers=tenant.headers)


def write_sample(env: Env, name: str, files: dict[str, str]) -> Path:
    root = Path(env.state.settings.code_examples_dir) / name
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content)
    return root


async def test_archive_repository_is_indexed_end_to_end(env: Env, tenant: Tenant) -> None:
    accepted = await upload_repository(env, tenant, ALL_LANGUAGES)
    assert accepted["version"]["status"] == "pending"  # returned before the job runs
    assert accepted["repository"]["source"] == {
        "type": "archive", "url": None, "ref": None, "sample": None, "filename": "repo.zip",
    }  # fmt: skip
    repository_id = accepted["repository"]["id"]
    repository = (await get(env, tenant, f"/{repository_id}")).json()
    version = repository["current_version"]
    assert version["status"] == "ready", version
    assert version["progress"] == 100
    assert version["stage"] == "ready"
    assert version["stats"]["languages"] == {
        "python": 14,
        "javascript": 4,
        "typescript": 3,
        "java": 6,
    }
    assert version["stats"]["symbols"]["endpoint"] == 13
    assert version["stats"]["search_chunks"] > 0
    assert version["embedding_model"] == "nexus/deterministic-hashing-v1"
    assert repository["latest_version"]["id"] == version["id"]

    tree = (await get(env, tenant, f"/{repository_id}/tree")).json()
    assert tree["count"] == len(ALL_LANGUAGES)
    by_path = {item["path"]: item for item in tree["files"]}
    assert by_path["bank/broken.py"]["parse_status"] == "partial"
    assert by_path["bank/README.md"] == {
        "path": "bank/README.md", "language": None, "role": "docs", "size": 51, "line_count": 3,
        "parse_status": "not_parsed", "parse_error_count": 0,
    }  # fmt: skip
    assert by_path["core/pom.xml"]["role"] == "manifest"
    assert by_path["bank/accounts/tests/test_services.py"]["role"] == "test"

    file = (
        await get(env, tenant, f"/{repository_id}/files", path="bank/accounts/services.py")
    ).json()
    assert file["content"] == PYTHON_REPO["bank/accounts/services.py"]
    assert [s["name"] for s in file["symbols"]][:3] == [
        "services",
        "remaining_limit",
        "spent_today",
    ]
    assert (await get(env, tenant, f"/{repository_id}/files", path="nope.py")).status_code == 404

    endpoints = (await get(env, tenant, f"/{repository_id}/symbols", kind="endpoint")).json()
    assert endpoints["count"] == 13
    found = (
        await get(env, tenant, f"/{repository_id}/symbols", q="daily_limit", kind="function")
    ).json()
    assert [s["qualified_name"] for s in found["results"]] == [
        "bank.accounts.services.update_daily_limit"
    ]
    target = found["results"][0]
    page = (
        await get(env, tenant, f"/{repository_id}/symbols", path="bank/accounts/views.py", limit=2)
    ).json()
    assert page["count"] > 2
    assert len(page["results"]) == 2

    # File-level graph: files, manifests, declared dependencies, aggregated edges with provenance.
    graph = (await get(env, tenant, f"/{repository_id}/graph")).json()
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert "dependency:pip:django" in nodes
    services_id = next(n["id"] for n in graph["nodes"] if n["path"] == "bank/accounts/services.py")
    views_id = next(n["id"] for n in graph["nodes"] if n["path"] == "bank/accounts/views.py")
    edge = next(e for e in graph["edges"] if (e["source"], e["target"]) == (views_id, services_id))
    assert (edge["kind"], edge["provenance"], edge["confidence"]) == ("IMPORTS", "static", 1.0)
    assert graph["truncated"] is False
    small = (await get(env, tenant, f"/{repository_id}/graph", limit=3)).json()
    assert len(small["nodes"]) == 3
    assert small["truncated"] is True

    # Symbol-level graph around a function.
    around = (
        await get(
            env, tenant, f"/{repository_id}/graph", level="symbol", focus=target["id"], depth=2
        )
    ).json()
    labels = {node["label"] for node in around["nodes"]}
    assert {"update_daily_limit", "daily_limit", "PATCH /api/accounts/{pk}/daily-limit/"} <= labels
    assert {e["provenance"] for e in around["edges"]} == {"static", "inferred"}
    by_file = (
        await get(
            env, tenant, f"/{repository_id}/graph", level="symbol", focus="bank/accounts/models.py"
        )
    ).json()
    assert {"Account", "Transaction"} <= {n["label"] for n in by_file["nodes"]}
    overview = (await get(env, tenant, f"/{repository_id}/graph", level="symbol", limit=10)).json()
    assert len(overview["nodes"]) == 10
    missing = await get(
        env, tenant, f"/{repository_id}/graph", level="symbol", focus=str(uuid.uuid4())
    )
    assert missing.status_code == 404
    assert (
        await get(env, tenant, f"/{repository_id}/graph", level="symbol", focus="x.py")
    ).status_code == 404

    # Change impact of the service function: the view method and endpoint statically, the tests inferred.
    impact = (await get(env, tenant, f"/{repository_id}/impact", symbol_id=target["id"])).json()
    static = {item["qualified_name"]: item for item in impact["static"]}
    assert static["bank.accounts.views.AccountViewSet.daily_limit"]["distance"] == 1
    assert static["PATCH /api/accounts/{pk}/daily-limit/"]["via"] == ["EXPOSES"]
    # The unit test calls the function (static); the API test reaches it only through the endpoint it
    # requests, a TESTS edge inferred from the test-client route.
    unit = static["bank.accounts.tests.test_services.test_rejects_non_positive_limit"]
    assert "CALLS" in unit["via"]
    inferred = {item["qualified_name"] for item in impact["inferred"]}
    assert inferred == {"bank.accounts.tests.test_services.test_patch_endpoint"}
    assert {t["name"] for t in impact["tests"]} >= {
        "test_rejects_non_positive_limit",
        "test_patch_endpoint",
    }
    assert [e["name"] for e in impact["endpoints"]] == ["PATCH /api/accounts/{pk}/daily-limit/"]
    assert "bank/accounts/views.py" in impact["files"]
    by_path_impact = (
        await get(env, tenant, f"/{repository_id}/impact", path="bank/accounts/models.py")
    ).json()
    assert by_path_impact["target"]["kind"] == "file"
    assert "bank/accounts/services.py" in {item["path"] for item in by_path_impact["static"]}
    shallow = (
        await get(env, tenant, f"/{repository_id}/impact", symbol_id=target["id"], depth=1)
    ).json()
    assert all(item["distance"] == 1 for item in shallow["static"] + shallow["inferred"])
    assert (await get(env, tenant, f"/{repository_id}/impact")).status_code == 400
    both = await get(env, tenant, f"/{repository_id}/impact", path="a.py", symbol_id=target["id"])
    assert both.status_code == 400
    assert (await get(env, tenant, f"/{repository_id}/impact", path="nope.py")).status_code == 404
    assert (
        await get(env, tenant, f"/{repository_id}/impact", symbol_id=str(uuid.uuid4()))
    ).status_code == 404

    # Semantic search (deterministic embedder: word overlap) returns the function with its code.
    search = await env.client.post(
        f"{BASE}/{repository_id}/search",
        json={"query": "update daily limit new_limit must be positive", "top_k": 3},
        headers=tenant.headers,
    )
    assert search.status_code == 200, search.text
    results = search.json()
    assert results["embedding_simulated"] is True
    assert (
        results["results"][0]["symbol"]["qualified_name"]
        == "bank.accounts.services.update_daily_limit"
    )
    assert "raise ValueError" in results["results"][0]["snippet"]
    readme = await env.client.post(
        f"{BASE}/{repository_id}/search",
        json={"query": "The daily limit is configured per account", "top_k": 1},
        headers=tenant.headers,
    )
    assert readme.json()["results"][0]["path"] == "bank/README.md"
    assert readme.json()["results"][0]["kind"] == "file"

    summary = (await get(env, tenant, f"/{repository_id}/summary")).json()
    assert [lang["language"] for lang in summary["languages"]] == [
        "python",
        "java",
        "javascript",
        "typescript",
    ]
    assert {m["name"] for m in summary["models"]} == {
        "Account",
        "Transaction",
        "Order",
        "Line",
        "User",
        "Customer",
    }
    assert {e["framework"] for e in summary["endpoints"]} == {
        "django", "django-rest-framework", "flask", "fastapi", "express", "spring",
    }  # fmt: skip
    assert summary["tests"]["count"] == 5
    assert {(d["ecosystem"], d["name"]) for d in summary["dependencies"]} >= {
        ("pip", "django"), ("npm", "express"), ("maven", "org.springframework:spring-webmvc"),
        ("gradle", "com.google.guava:guava"),
    }  # fmt: skip
    assert {e["kind"] for e in summary["entry_points"]} == {
        "script",
        "main",
        "application",
        "server",
    }
    assert "bank/bank/settings.py" in summary["configuration_files"]
    dead = {c["qualified_name"] for c in summary["dead_code_candidates"]}
    assert "bank.accounts.services.legacy_export" in dead
    assert "bank.accounts.services.update_daily_limit" not in dead
    assert "bank.accounts.models.Account.__str__" not in dead
    assert summary["parse_errors"] == [{"path": "bank/broken.py", "status": "partial", "errors": 1}]
    assert summary["counts"]["edges"]["TESTS"]["static"] == 0
    assert summary["counts"]["edges"]["CALLS"]["static"] > 0
    assert len(summary["limitations"]) >= 5
    assert {m["name"] for m in summary["modules"]} >= {"bank", "core", "web"}

    archive = await get(env, tenant, f"/{repository_id}/archive")
    assert archive.status_code == 200
    assert archive.headers["content-type"] == "application/gzip"
    assert archive.headers["x-nexus-content-hash"] == version["content_hash"]
    assert 'filename="mixed-v1.tar.gz"' in archive.headers["content-disposition"]
    files = unpack(archive.content)
    assert files == {path: content.encode() for path, content in ALL_LANGUAGES.items()}
    assert manifest_hash(files) == version["content_hash"]

    versions = (await get(env, tenant, f"/{repository_id}/versions")).json()
    assert [v["number"] for v in versions] == [1]
    async with env.state.sessions() as session:
        actions = [
            e.payload["action"] for e in (await session.execute(select(OutboxEvent))).scalars()
        ]
    assert {"repository.created", "repository.indexed"} <= set(actions)


async def test_sample_source_sync_and_deduplication(env: Env, tenant: Tenant) -> None:
    write_sample(
        env,
        "mini",
        {"app.py": "def run():\n    return helper()\n\n\ndef helper():\n    return 1\n"},
    )
    created = await create_json(env, tenant, "Mini", {"type": "sample", "name": "mini"})
    assert created.status_code == 202, created.text
    repository_id = created.json()["repository"]["id"]
    first = (await get(env, tenant, f"/{repository_id}")).json()["current_version"]
    assert first["status"] == "ready"

    # Identical content: a new version that reuses the earlier analysis and snapshot.
    synced = await env.client.post(f"{BASE}/{repository_id}/sync", headers=tenant.headers)
    assert synced.status_code == 202
    second = (await get(env, tenant, f"/{repository_id}")).json()["current_version"]
    assert second["number"] == 2
    assert second["deduplicated_from_id"] == first["id"]
    assert second["content_hash"] == first["content_hash"]
    assert second["stats"]["deduplicated_from_version"] == 1
    summary = (await get(env, tenant, f"/{repository_id}/summary")).json()
    assert summary["version_id"] == second["id"]
    assert summary["counts"]["symbols"]["function"] == 2
    tree = (await get(env, tenant, f"/{repository_id}/tree", version_id=second["id"])).json()
    assert [f["path"] for f in tree["files"]] == ["app.py"]
    search = await env.client.post(
        f"{BASE}/{repository_id}/search",
        json={"query": "helper", "top_k": 2},
        headers=tenant.headers,
    )
    assert search.json()["results"]

    # Changed content: a new analysis.
    write_sample(env, "mini", {"lib.py": "def extra():\n    return 2\n"})
    await env.client.post(f"{BASE}/{repository_id}/sync", headers=tenant.headers)
    third = (await get(env, tenant, f"/{repository_id}")).json()["current_version"]
    assert third["number"] == 3
    assert third["deduplicated_from_id"] is None
    assert third["stats"]["files"] == 2
    old = (await get(env, tenant, f"/{repository_id}/tree", version_id=first["id"])).json()
    assert old["count"] == 1  # earlier versions stay readable

    # One sync at a time.
    env.jobs.run_ingestion = False
    assert (
        await env.client.post(f"{BASE}/{repository_id}/sync", headers=tenant.headers)
    ).status_code == 202
    busy = await env.client.post(f"{BASE}/{repository_id}/sync", headers=tenant.headers)
    assert busy.status_code == 409
    assert busy.json()["code"] == "sync_in_progress"
    pending = (await get(env, tenant, f"/{repository_id}")).json()["latest_version"]
    not_ready = await get(env, tenant, f"/{repository_id}/tree", version_id=pending["id"])
    assert (not_ready.status_code, not_ready.json()["code"]) == (409, "version_not_ready")
    with_upload = await env.client.post(
        f"{BASE}/{repository_id}/sync",
        files={"file": ("x.zip", make_zip({"a.py": "1"}))},
        headers=tenant.headers,
    )
    assert with_upload.json()["code"] == "unexpected_archive"


@pytest.mark.skipif(GIT is None, reason="git is not installed")
async def test_git_source_clones_and_indexes(
    env: Env, tenant: Tenant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = _bare_repository(
        tmp_path, {"src/app.py": "import os\n\n\ndef main():\n    return os.getcwd()\n"}
    )
    monkeypatch.setattr(sources, "run_limited", local_https_runner(bare))
    monkeypatch.setattr(sources, "ensure_destination_allowed", _allow_everything)
    monkeypatch.setattr(repositories_api, "ensure_destination_allowed", _allow_everything)
    created = await create_json(
        env,
        tenant,
        "Remote",
        {"type": "git", "url": "https://git.example.com/org/remote.git", "ref": "main"},
    )
    assert created.status_code == 202, created.text
    repository = (await get(env, tenant, f"/{created.json()['repository']['id']}")).json()
    assert repository["source"]["url"] == "https://git.example.com/org/remote.git"
    version = repository["current_version"]
    assert version["status"] == "ready", version
    assert len(version["commit_sha"]) == 40
    archive = await get(env, tenant, f"/{repository['id']}/archive")
    assert archive.headers["x-nexus-commit"] == version["commit_sha"]
    assert list(unpack(archive.content)) == ["src/app.py"]  # no .git directory in the snapshot
    resync = await env.client.post(f"{BASE}/{repository['id']}/sync", headers=tenant.headers)
    assert resync.status_code == 202
    latest = (await get(env, tenant, f"/{repository['id']}")).json()["current_version"]
    assert latest["deduplicated_from_id"] == version["id"]


async def test_validation_errors(env: Env, tenant: Tenant) -> None:
    cases = [
        ({"type": "git", "url": "http://github.com/o/r"}, 400, "repository_url_not_allowed"),
        (
            {"type": "git", "url": "https://169.254.169.254/latest/meta-data"},
            400,
            "repository_url_not_allowed",
        ),
        (
            {"type": "git", "url": "https://github.com/o/r", "ref": "--upload-pack=x"},
            400,
            "invalid_ref",
        ),
        ({"type": "sample", "name": "does-not-exist"}, 400, "unknown_sample"),
        ({"type": "svn", "url": "x"}, 400, "validation_error"),
    ]
    for source, status, code in cases:
        response = await create_json(env, tenant, "bad", source)
        assert (response.status_code, response.json()["code"]) == (status, code), source
    malformed = await env.client.post(
        BASE, content=b"{", headers={**tenant.headers, "content-type": "application/json"}
    )
    assert malformed.json()["code"] == "validation_error"
    no_file = await env.client.post(
        BASE, data={"workspace_id": str(tenant.workspace_id), "name": "x"}, files={"other": ("a", b"b")},
        headers=tenant.headers,
    )  # fmt: skip
    assert (no_file.status_code, no_file.json()["errors"][0]["field"]) == (400, "file")
    bad_form = await env.client.post(
        BASE, data={"workspace_id": "not-a-uuid", "name": "x"}, files={"file": ("a.zip", b"PK\x03\x04")},
        headers=tenant.headers,
    )  # fmt: skip
    assert bad_form.json()["code"] == "validation_error"
    text_file = await env.client.post(
        BASE, data={"workspace_id": str(tenant.workspace_id), "name": "t"}, files={"file": ("a.zip", b"hello")},
        headers=tenant.headers,
    )  # fmt: skip
    assert (text_file.status_code, text_file.json()["code"]) == (415, "unsupported_archive")
    huge = await env.client.post(
        BASE, data={"workspace_id": str(tenant.workspace_id), "name": "h"},
        files={"file": ("a.zip", b"PK\x03\x04" + b"0" * (1_048_576 + 10))}, headers=tenant.headers,
    )  # fmt: skip
    assert huge.status_code == 413

    env.jobs.run_ingestion = False
    first = await upload_repository(env, tenant, {"a.py": "x = 1\n"}, name="Archive")
    duplicate = await env.client.post(
        BASE, data={"workspace_id": str(tenant.workspace_id), "name": "Archive"},
        files={"file": ("a.zip", make_zip({"a.py": "1"}))}, headers=tenant.headers,
    )  # fmt: skip
    assert duplicate.status_code == 409
    repository_id = first["repository"]["id"]
    not_ready = await get(env, tenant, f"/{repository_id}/summary")
    assert (not_ready.status_code, not_ready.json()["code"]) == (409, "repository_not_ready")
    assert "pending" in not_ready.json()["detail"]
    assert (
        await get(env, tenant, f"/{repository_id}/tree", version_id=str(uuid.uuid4()))
    ).status_code == 404
    no_archive = await env.client.post(f"{BASE}/{repository_id}/sync", headers=tenant.headers)
    assert no_archive.json()["code"] == "archive_required"


async def test_failed_indexing_is_reported(env: Env, tenant: Tenant) -> None:
    unsafe = await upload_repository(
        env, tenant, {}, name="Unsafe", archive=make_tar({"a/../../x.py": "1"})
    )
    version = (await get(env, tenant, f"/{unsafe['repository']['id']}")).json()["latest_version"]
    assert (version["status"], version["error_code"], version["attempts"]) == (
        "failed",
        "unsafe_archive",
        1,
    )
    empty = await upload_repository(
        env, tenant, {}, name="Empty", archive=make_zip({"logo.png": b"\x89PNG"})
    )
    version = (await get(env, tenant, f"/{empty['repository']['id']}")).json()["latest_version"]
    assert version["error_code"] == "empty_repository"
    assert version["stage"] == "failed"
    async with env.state.sessions() as session:
        failures = [
            e.payload for e in (await session.execute(select(OutboxEvent))).scalars()
            if e.payload["action"] == "repository.indexing_failed"
        ]  # fmt: skip
    assert len(failures) == 2


async def test_permissions_and_cross_tenant_isolation(env: Env, tenant: Tenant) -> None:
    accepted = await upload_repository(env, tenant, PYTHON_REPO, name="Alpha bank")
    repository_id = accepted["repository"]["id"]
    version_id = accepted["version"]["id"]
    symbol_id = (await get(env, tenant, f"/{repository_id}/symbols", kind="function")).json()[
        "results"
    ][0]["id"]

    token, user_id = add_principal(
        env.authorizer,
        organization_id=tenant.organization_id,
        workspaces={tenant.workspace_id: "internal"},
        permissions=frozenset({"repository:read"}),
    )
    reader = Tenant(tenant.organization_id, tenant.workspace_id, token, user_id)
    assert (await get(env, reader, f"/{repository_id}/summary")).status_code == 200
    assert (await get(env, reader, f"/{repository_id}/archive")).status_code == 200
    denied = await create_json(env, reader, "x", {"type": "sample", "name": "mini"})
    assert denied.status_code == 403
    assert (
        await env.client.post(f"{BASE}/{repository_id}/sync", headers=reader.headers)
    ).status_code == 403
    assert (
        await env.client.delete(f"{BASE}/{repository_id}", headers=reader.headers)
    ).status_code == 403

    beta = make_tenant(env.authorizer)
    requests = [
        ("GET", f"/{repository_id}", None),
        ("GET", f"/{repository_id}/versions", None),
        ("GET", f"/{repository_id}/tree", None),
        ("GET", f"/{repository_id}/files?path=bank/accounts/services.py", None),
        ("GET", f"/{repository_id}/symbols", None),
        ("GET", f"/{repository_id}/graph", None),
        ("GET", f"/{repository_id}/impact?symbol_id={symbol_id}", None),
        ("GET", f"/{repository_id}/summary", None),
        ("GET", f"/{repository_id}/archive?version_id={version_id}", None),
        ("POST", f"/{repository_id}/search", {"query": "limit"}),
        ("POST", f"/{repository_id}/sync", None),
        ("DELETE", f"/{repository_id}", None),
    ]
    for method, path, body in requests:
        response = await env.client.request(
            method, f"{BASE}{path}", json=body, headers=beta.headers
        )
        assert response.status_code == 404, (method, path, response.status_code)
    listing = await env.client.get(
        BASE, params={"workspace_id": str(tenant.workspace_id)}, headers=beta.headers
    )
    assert listing.status_code == 404
    foreign = await create_json(env, Tenant(beta.organization_id, tenant.workspace_id, beta.token, beta.user_id),
                                "x", {"type": "sample", "name": "mini"})  # fmt: skip
    assert foreign.status_code == 404
    own = await env.client.get(
        BASE, params={"workspace_id": str(tenant.workspace_id)}, headers=tenant.headers
    )
    assert [r["name"] for r in own.json()] == ["Alpha bank"]

    # Qdrant: the tenant filter excludes Alpha's vectors for Beta's scope, even with Alpha's IDs and an
    # attempt to override the tenant fields through the payload match.
    vector = DeterministicEmbedder().embed_query("update daily limit")
    alpha_scope = TenantScope(tenant.organization_id, tenant.workspace_id)
    beta_scope = TenantScope(beta.organization_id, beta.workspace_id)
    match = {"repository_id": repository_id, "version_id": version_id}
    assert env.index.search_scoped(COLLECTION, alpha_scope, vector=vector, match=match, limit=5)
    leaked = env.index.search_scoped(
        COLLECTION, beta_scope, vector=vector, limit=50,
        match={**match, "organization_id": str(tenant.organization_id), "workspace_id": str(tenant.workspace_id)},
    )  # fmt: skip
    assert leaked == []
    assert env.index.count(COLLECTION, beta_scope) == 0
    assert env.index.count(COLLECTION, alpha_scope) > 0


async def test_delete_purges_everything(env: Env, tenant: Tenant) -> None:
    accepted = await upload_repository(env, tenant, PYTHON_REPO, name="Temporary")
    repository_id = accepted["repository"]["id"]
    scope = TenantScope(tenant.organization_id, tenant.workspace_id)
    prefix = repository_prefix(
        tenant.organization_id, tenant.workspace_id, uuid.UUID(repository_id)
    )
    assert env.index.count(COLLECTION, scope) > 0
    assert env.store.exists(prefix)
    deleted = await env.client.delete(f"{BASE}/{repository_id}", headers=tenant.headers)
    assert deleted.status_code == 204
    assert (await get(env, tenant, f"/{repository_id}")).status_code == 404
    assert env.index.count(COLLECTION, scope) == 0
    assert not env.store.exists(prefix)
    async with env.state.sessions() as session:
        assert (await session.execute(select(func.count()).select_from(CodeFile))).scalar_one() == 0
        actions = [
            e.payload["action"] for e in (await session.execute(select(OutboxEvent))).scalars()
        ]
    assert "repository.deleted" in actions
    again = await upload_repository(
        env, tenant, {"a.py": "x = 1\n"}, name="Temporary"
    )  # the name is free again
    assert again["repository"]["name"] == "Temporary"


async def test_worker_tasks_retry_transient_failures(
    env: Env, tenant: Tenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "dependencies", lambda: env.deps)
    env.jobs.run_ingestion = False
    accepted = await upload_repository(
        env, tenant, {"a.py": "def f():\n    return 1\n"}, name="Flaky"
    )
    version_id = accepted["version"]["id"]
    env.store.failing = True  # the upload cannot be read back
    exhausted = await asyncio.to_thread(
        worker.index_repository_task.apply, args=[version_id, "corr"]
    )
    assert exhausted.result == "failed"
    async with env.state.sessions() as session:
        version = await session.get(RepositoryVersion, uuid.UUID(version_id))
        assert version is not None
        assert (version.status, version.error_code, version.attempts) == (
            "failed",
            "temporary_failure",
            5,
        )
    env.store.failing = False
    synced = await env.client.post(
        f"{BASE}/{accepted['repository']['id']}/sync",
        files={"file": ("a.zip", make_zip({"a.py": "def f():\n    return 1\n"}))},
        headers=tenant.headers,
    )
    assert synced.status_code == 202
    second = synced.json()["version"]["id"]
    done = await asyncio.to_thread(worker.index_repository_task.apply, args=[second, "corr-2"])
    assert done.result == "ready"
    repeat = await asyncio.to_thread(worker.index_repository_task.apply, args=[second, "corr-3"])
    assert repeat.result == "skipped"  # duplicate deliveries do nothing
    not_deleted = await asyncio.to_thread(
        worker.purge_repository_task.apply, args=[accepted["repository"]["id"]]
    )
    assert not_deleted.result is False  # only deleted repositories are purged


async def test_sweeper_requeues_lost_repository_jobs(env: Env, tenant: Tenant) -> None:
    write_sample(env, "mini", {"a.py": "x = 1\n"})
    env.jobs.run_ingestion = False
    created = await create_json(env, tenant, "Lost", {"type": "sample", "name": "mini"})
    version_id = uuid.UUID(created.json()["version"]["id"])
    env.jobs.indexed.clear()
    async with env.state.sessions() as session, session.begin():
        await session.execute(
            update(RepositoryVersion)
            .where(RepositoryVersion.id == version_id)
            .values(updated_at=datetime.now(UTC) - timedelta(hours=1))
        )
    stop = asyncio.Event()
    task = asyncio.create_task(main_module._requeue_stale(env.state, stop))
    for _ in range(100):
        if env.jobs.indexed:
            break
        await asyncio.sleep(0.05)
    stop.set()
    await task
    assert env.jobs.indexed == [version_id]


async def test_bundled_banking_api_sample(env: Env, tenant: Tenant) -> None:
    source = REPOSITORY_ROOT / "examples" / "banking-api"
    if not source.is_dir():
        pytest.skip("examples/banking-api is not present")
    shutil.copytree(source, Path(env.state.settings.code_examples_dir) / "banking-api")
    created = await create_json(
        env, tenant, "Banking API", {"type": "sample", "name": "banking-api"}
    )
    assert created.status_code == 202, created.text
    repository_id = created.json()["repository"]["id"]
    version = (await get(env, tenant, f"/{repository_id}")).json()["current_version"]
    assert version["status"] == "ready", version
    summary = (await get(env, tenant, f"/{repository_id}/summary")).json()
    assert {"Account", "Transaction"} <= {m["name"] for m in summary["models"]}
    assert all(m["framework"] == "django" for m in summary["models"])
    assert any(e["route"].startswith("/api/accounts/") for e in summary["endpoints"])
    assert ("pip", "django") in {(d["ecosystem"], d["name"]) for d in summary["dependencies"]}
    assert summary["tests"]["count"] >= 10
    archive = await get(env, tenant, f"/{repository_id}/archive")
    names = set(unpack(archive.content))
    assert "manage.py" in names
    assert not any(".ruff_cache" in name or "__pycache__" in name for name in names)
