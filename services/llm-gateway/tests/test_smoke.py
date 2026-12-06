"""Smoke test: migrations, lifespan, health, provider creation, and one simulated completion."""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import Tenant, chat, create_model, create_provider

pytestmark = pytest.mark.anyio


async def test_simulated_completion_end_to_end(client: httpx.AsyncClient, tenant: Tenant) -> None:
    assert (await client.get("/health/ready")).json()["schema_revision"] == "0002"
    provider = await create_provider(client, tenant)
    await create_model(client, tenant, provider["id"], "echo")
    response = await chat(client, tenant, model="echo")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["nexus"]["simulated"] is True
    assert body["choices"][0]["message"]["content"].startswith("[Simulated]")
