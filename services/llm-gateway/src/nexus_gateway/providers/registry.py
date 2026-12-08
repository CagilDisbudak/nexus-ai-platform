"""Provider kind metadata and construction of provider clients."""

from __future__ import annotations

from dataclasses import dataclass

from nexus_gateway.models import ModelDeployment, Provider
from nexus_gateway.providers.deterministic import DeterministicProvider
from nexus_gateway.providers.litellm_provider import LiteLLMProvider
from nexus_gateway.providers.types import ChatProvider


@dataclass(frozen=True, slots=True)
class KindDefaults:
    label: str
    is_local: bool
    max_data_classification: str
    requires_base_url: bool
    default_base_url: str | None = None
    verified: bool = True  # False: configuration exists but no live verification has been performed


KIND_DEFAULTS: dict[str, KindDefaults] = {
    "deterministic": KindDefaults("Deterministic (simulated)", True, "restricted", False),
    "lm_studio": KindDefaults(
        "LM Studio", True, "restricted", True, "http://host.docker.internal:1234/v1"
    ),
    "ollama": KindDefaults("Ollama", True, "restricted", True, "http://host.docker.internal:11434"),
    "openai_compatible": KindDefaults("OpenAI-compatible endpoint", False, "internal", True),
    "openai": KindDefaults("OpenAI", False, "internal", False, verified=False),
    "anthropic": KindDefaults("Anthropic", False, "internal", False, verified=False),
    "gemini": KindDefaults("Google Gemini", False, "internal", False, verified=False),
    "bedrock": KindDefaults("Amazon Bedrock", False, "internal", False, verified=False),
}

CLASSIFICATION_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


def classification_permits(provider_max: str, workspace_classification: str) -> bool:
    """A provider may receive data up to its configured maximum classification."""
    return CLASSIFICATION_RANK[provider_max] >= CLASSIFICATION_RANK[workspace_classification]


def build_provider(provider: Provider, model: ModelDeployment, api_key: str | None) -> ChatProvider:
    if provider.kind == "deterministic":
        return DeterministicProvider(
            provider_key=str(provider.id),
            model=model.provider_model,
            settings=provider.settings or {},
        )
    return LiteLLMProvider(
        kind=provider.kind,
        model=model.provider_model,
        base_url=provider.base_url,
        api_key=api_key,
        timeout=float(provider.timeout_seconds),
        settings=provider.settings or {},
    )
