"""Cross-tenant isolation (DEMO-007, Phase 3 acceptance criterion 3).

Two organizations upload the same document. Neither can see, change, or retrieve the other's knowledge bases,
documents, chunks, or vectors — through the API or directly through the vector index with its own scope.
"""

from __future__ import annotations

import uuid

import pytest

from nexus_knowledge.embeddings import DeterministicEmbedder
from nexus_knowledge.vectors import TenantScope
from tests.conftest import POLICY, Env, Tenant, ask, create_kb, make_tenant, upload

pytestmark = pytest.mark.anyio
COLLECTION = "nexus_chunks_deterministic_nexus_deterministic_hashing_v1_256"


async def _setup(env: Env) -> tuple[Tenant, Tenant, dict[str, str]]:
    alpha, beta = make_tenant(env.authorizer), make_tenant(env.authorizer)
    kb = await create_kb(env, alpha, name="Alpha policies")
    uploaded = (await upload(env, alpha, kb["id"], "policy.md", POLICY)).json()
    ids = {
        "kb": kb["id"],
        "document": uploaded["document"]["id"],
        "version": uploaded["version"]["id"],
    }
    # Beta has the same content in its own knowledge base: identical vectors exist in both tenants.
    beta_kb = await create_kb(env, beta, name="Beta policies")
    beta_upload = await upload(env, beta, beta_kb["id"], "policy.md", POLICY)
    assert beta_upload.json()["deduplicated"] is False  # deduplication never crosses tenants
    ids["beta_kb"] = beta_kb["id"]
    return alpha, beta, ids


async def test_other_organizations_resources_are_not_found(env: Env) -> None:
    alpha, beta, ids = await _setup(env)
    client = env.client
    requests = [
        ("GET", f"/api/v1/knowledge/bases/{ids['kb']}", None),
        ("PATCH", f"/api/v1/knowledge/bases/{ids['kb']}", {"name": "pwned"}),
        ("DELETE", f"/api/v1/knowledge/bases/{ids['kb']}", None),
        ("GET", f"/api/v1/knowledge/bases/{ids['kb']}/documents", None),
        ("GET", f"/api/v1/knowledge/documents/{ids['document']}", None),
        ("GET", f"/api/v1/knowledge/documents/{ids['document']}/versions", None),
        ("DELETE", f"/api/v1/knowledge/documents/{ids['document']}", None),
        ("GET", f"/api/v1/knowledge/versions/{ids['version']}/chunks", None),
        ("POST", f"/api/v1/knowledge/versions/{ids['version']}/retry", None),
    ]
    for method, path, body in requests:
        response = await client.request(method, path, json=body, headers=beta.headers)
        assert response.status_code == 404, (method, path, response.status_code)
    upload_attempt = await upload(env, beta, ids["kb"], "evil.md", b"# injected")
    assert upload_attempt.status_code == 404
    new_version = await client.post(
        f"/api/v1/knowledge/documents/{ids['document']}/versions",
        files={"file": ("policy.md", b"# replaced")},
        headers=beta.headers,
    )
    assert new_version.status_code == 404
    # Listing another organization's workspace is refused as well.
    listing = await client.get(
        "/api/v1/knowledge/bases",
        params={"workspace_id": str(alpha.workspace_id)},
        headers=beta.headers,
    )
    assert listing.status_code == 404
    # Alpha's resources are unchanged.
    still = await client.get(f"/api/v1/knowledge/bases/{ids['kb']}", headers=alpha.headers)
    assert still.json()["name"] == "Alpha policies"
    assert still.json()["document_count"] == 1


async def test_queries_never_return_other_tenants_chunks(env: Env) -> None:
    alpha, beta, ids = await _setup(env)
    # Naming another tenant's knowledge base is refused, not silently ignored.
    refused = await ask(env, beta, "How long do refunds take?", knowledge_base_ids=[ids["kb"]])
    assert refused.status_code == 404
    # Querying another tenant's workspace is refused.
    foreign = await env.client.post(
        "/api/v1/knowledge/query",
        json={"workspace_id": str(alpha.workspace_id), "question": "refunds", "mode": "extractive"},
        headers=beta.headers,
    )
    assert foreign.status_code == 404
    # Beta's own query only cites Beta's document.
    answer = (
        await ask(
            env, beta, "Refunds are issued within how many days after the returned item arrives?"
        )
    ).json()
    assert answer["status"] == "answered"
    assert {c["knowledge_base_id"] for c in answer["sources"]} == {ids["beta_kb"]}
    assert ids["document"] not in {c["document_id"] for c in answer["sources"]}


async def test_vector_index_scope_filters_identical_vectors(env: Env) -> None:
    alpha, beta, ids = await _setup(env)
    query = DeterministicEmbedder().embed_query("Refunds are issued within 14 days")
    alpha_scope = TenantScope(alpha.organization_id, alpha.workspace_id)
    beta_scope = TenantScope(beta.organization_id, beta.workspace_id)
    # Beta's scope with Alpha's knowledge base ID: the tenant filter still excludes every Alpha point.
    leaked = env.index.search(
        COLLECTION,
        beta_scope,
        knowledge_base_ids=[uuid.UUID(ids["kb"])],
        vector=query,
        limit=100,
        score_threshold=-1.0,
    )
    assert leaked == []
    # A scope that mixes Alpha's organization with Beta's workspace matches nothing either.
    mixed = TenantScope(alpha.organization_id, beta.workspace_id)
    assert (
        env.index.search(
            COLLECTION,
            mixed,
            knowledge_base_ids=[uuid.UUID(ids["kb"]), uuid.UUID(ids["beta_kb"])],
            vector=query,
            limit=100,
            score_threshold=-1.0,
        )
        == []
    )
    own = env.index.search(
        COLLECTION,
        alpha_scope,
        knowledge_base_ids=[uuid.UUID(ids["kb"])],
        vector=query,
        limit=100,
        score_threshold=-1.0,
    )
    assert own
    assert env.index.count(COLLECTION, alpha_scope) == env.index.count(COLLECTION, beta_scope) > 0
    # Deleting in one tenant never touches the other.
    env.index.delete_knowledge_base(COLLECTION, beta_scope, uuid.UUID(ids["kb"]))
    assert env.index.count(COLLECTION, alpha_scope) > 0
