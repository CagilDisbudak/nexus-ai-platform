"""Model discovery and capability detection for configured providers.

Local and OpenAI-compatible servers are asked for their model lists; cloud providers use LiteLLM's bundled
catalog (no network call). Capabilities come from LiteLLM's model metadata when the model is known; otherwise
conservative defaults are returned and administrators confirm them.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx
import litellm

from nexus_gateway.models import Provider
from nexus_gateway.providers import bedrock
from nexus_gateway.providers.litellm_provider import LITELLM_PREFIX
from nexus_service.errors import ProblemError

_CATALOG_LIMIT = 200


@dataclass(slots=True)
class DiscoveredModel:
    provider_model: str
    display_name: str
    source: str  # "provider" (reported by the endpoint) or "catalog" (LiteLLM metadata)
    model_type: str | None = None
    loaded: bool | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool = True
    supports_tools: bool = False
    supports_structured_output: bool = False
    supports_vision: bool = False
    input_cost_per_million: Decimal | None = None
    output_cost_per_million: Decimal | None = None


def detect_capabilities(kind: str, provider_model: str) -> dict[str, Any]:
    """Capabilities and pricing from LiteLLM's bundled metadata, if the model is known."""
    if kind == "deterministic":
        return {
            "supports_tools": True,
            "supports_structured_output": True,
            "context_window": 32768,
            "max_output_tokens": 4096,
        }
    try:
        info: dict[str, Any] = dict(
            litellm.get_model_info(f"{LITELLM_PREFIX[kind]}/{provider_model}")
        )
    except Exception:  # noqa: BLE001 - unknown models simply have no metadata
        return {}
    detected: dict[str, Any] = {
        "supports_tools": bool(info.get("supports_function_calling")),
        "supports_structured_output": bool(info.get("supports_response_schema")),
        "supports_vision": bool(info.get("supports_vision")),
    }
    if info.get("max_input_tokens"):
        detected["context_window"] = int(info["max_input_tokens"])
    if info.get("max_output_tokens"):
        detected["max_output_tokens"] = int(info["max_output_tokens"])
    for source, target in (
        ("input_cost_per_token", "input_cost_per_million"),
        ("output_cost_per_token", "output_cost_per_million"),
    ):
        if info.get(source) is not None:
            detected[target] = (Decimal(str(info[source])) * 1_000_000).quantize(
                Decimal("0.000001")
            )
    return detected


def _enrich(kind: str, model: DiscoveredModel) -> DiscoveredModel:
    detected = detect_capabilities(kind, model.provider_model)
    for field, value in detected.items():
        if getattr(model, field, None) in (None, False):
            setattr(model, field, value)
    return model


async def _get_json(
    client: httpx.AsyncClient, url: str, api_key: str | None, timeout: float
) -> Any:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = await client.get(url, headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise ProblemError(
            502, "provider_unreachable", f"Could not reach the provider: {type(exc).__name__}."
        ) from exc
    if response.status_code in (401, 403):
        raise ProblemError(
            502, "provider_auth_failed", "The provider rejected the configured credentials."
        )
    if response.status_code >= 400:
        raise ProblemError(
            502, "provider_error", f"The provider returned HTTP {response.status_code}."
        )
    return response.json()


async def discover_models(
    provider: Provider, api_key: str | None, client: httpx.AsyncClient
) -> list[DiscoveredModel]:
    kind = provider.kind
    timeout = float(min(provider.timeout_seconds, 15))
    if kind == "deterministic":
        return [
            _enrich(
                kind,
                DiscoveredModel(
                    "echo-1", "Deterministic echo (simulated)", "provider", "llm", True
                ),
            )
        ]

    if kind in {"openai", "lm_studio", "openai_compatible"} and (
        provider.base_url or kind == "openai"
    ):
        base = (provider.base_url or "https://api.openai.com/v1").rstrip("/")
        payload = await _get_json(client, f"{base}/models", api_key, timeout)
        models = [
            DiscoveredModel(item["id"], item["id"], "provider") for item in payload.get("data", [])
        ]
        if kind == "lm_studio":
            # LM Studio's native API adds the model type, context length, and load state.
            root = base.removesuffix("/v1")
            try:
                native = await _get_json(client, f"{root}/api/v0/models", None, timeout)
            except ProblemError:
                native = {}
            details = {item.get("id"): item for item in native.get("data", [])}
            for model in models:
                detail = details.get(model.provider_model, {})
                model.model_type = detail.get("type")
                model.loaded = detail.get("state") == "loaded" if "state" in detail else None
                if detail.get("max_context_length"):
                    model.context_window = int(detail["max_context_length"])
                model.supports_vision = detail.get("type") == "vlm"
            models = [model for model in models if model.model_type != "embeddings"]
        return [_enrich(kind, model) for model in models]

    if kind == "ollama" and provider.base_url:
        base = provider.base_url.rstrip("/")
        payload = await _get_json(client, f"{base}/api/tags", None, timeout)
        discovered: list[DiscoveredModel] = []
        for item in payload.get("models", []):
            model = DiscoveredModel(item["name"], item["name"], "provider", "llm")
            try:
                response = await client.post(
                    f"{base}/api/show", json={"model": item["name"]}, timeout=timeout
                )
                show = response.json() if response.status_code == 200 else {}
            except httpx.HTTPError:
                show = {}
            capabilities = set(show.get("capabilities") or [])
            model.supports_tools = "tools" in capabilities
            model.supports_vision = "vision" in capabilities
            for key, value in (show.get("model_info") or {}).items():
                if key.endswith(".context_length"):
                    model.context_window = int(value)
            discovered.append(_enrich(kind, model))
        return discovered

    if kind == "bedrock":
        try:
            region = bedrock.region_of(provider.settings)
            found = await asyncio.to_thread(bedrock.list_foundation_models, region)
        except Exception:  # noqa: BLE001 - no AWS credentials or no access: fall back to the catalog
            found = []
        if found:
            return [
                DiscoveredModel(
                    item["model_id"],
                    item["name"],
                    "provider",
                    item["kind"],
                    supports_streaming=item["supports_streaming"],
                    supports_vision=item["supports_vision"],
                )
                for item in found[:_CATALOG_LIMIT]
            ]

    # Cloud catalogs (no network call): Anthropic, Gemini, Bedrock.
    names = sorted(litellm.models_by_provider.get(LITELLM_PREFIX[kind], []))[:_CATALOG_LIMIT]
    return [_enrich(kind, DiscoveredModel(name, name, "catalog", "llm")) for name in names]
