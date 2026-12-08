"""Amazon Bedrock specifics (AWS-001, AWS-002, ADR-0043).

Authentication, in this order:

1. A Bedrock API key stored as the provider's credential: sent as a bearer token by LiteLLM.
2. Otherwise the AWS default credential chain of the gateway's process: IAM role (ECS task role, EC2 instance profile,
   EKS IRSA/Pod Identity), environment, or shared profile. NexusAI never stores AWS access keys.

The region comes from the provider's `settings.region` (default `us-east-1`). Model discovery calls
`bedrock:ListFoundationModels` with the same credentials and maps the response to NexusAI capabilities; without
credentials, discovery falls back to LiteLLM's static catalog.
"""

from __future__ import annotations

from typing import Any

DEFAULT_REGION = "us-east-1"


def region_of(settings: dict[str, Any] | None) -> str:
    region = str((settings or {}).get("region") or DEFAULT_REGION)
    if not region.replace("-", "").isalnum() or len(region) > 32:
        raise ValueError("Invalid AWS region.")
    return region


def litellm_arguments(settings: dict[str, Any] | None) -> dict[str, Any]:
    return {"aws_region_name": region_of(settings)}


def capabilities(summary: dict[str, Any]) -> dict[str, Any]:
    """NexusAI capability flags from one `modelSummaries` entry of ListFoundationModels."""
    inputs = set(summary.get("inputModalities") or [])
    outputs = set(summary.get("outputModalities") or [])
    return {
        "model_id": summary["modelId"],
        "name": summary.get("modelName") or summary["modelId"],
        "provider_name": summary.get("providerName"),
        "kind": "embedding" if "EMBEDDING" in outputs else "llm",
        "supports_vision": "IMAGE" in inputs,
        "supports_streaming": bool(summary.get("responseStreamingSupported")),
        "on_demand": "ON_DEMAND" in (summary.get("inferenceTypesSupported") or []),
        "active": (summary.get("modelLifecycle") or {}).get("status", "ACTIVE") == "ACTIVE",
    }


def list_foundation_models(region: str, client: Any | None = None) -> list[dict[str, Any]]:
    """Active text and embedding models available on demand in the region (blocking; run in a thread)."""
    if client is None:
        import boto3

        client = boto3.client("bedrock", region_name=region)
    response = client.list_foundation_models()
    models = [capabilities(item) for item in response.get("modelSummaries", [])]
    return [model for model in models if model["active"] and model["on_demand"]]
