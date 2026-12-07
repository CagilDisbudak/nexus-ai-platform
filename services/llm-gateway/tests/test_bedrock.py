"""Amazon Bedrock configuration and discovery without AWS credentials (Phase 10 AC1)."""

from __future__ import annotations

import boto3
import pytest
from botocore.stub import Stubber

from nexus_gateway.providers import bedrock
from nexus_gateway.providers.litellm_provider import LiteLLMProvider
from nexus_gateway.providers.types import ChatRequest

FAKE = {
    "aws_access_key_id": "testing",
    "aws_secret_access_key": "testing",
    "region_name": "eu-central-1",
}


def summary(model_id: str, **fields: object) -> dict[str, object]:
    return {
        "modelArn": f"arn:aws:bedrock:eu-central-1::foundation-model/{model_id}",
        "modelId": model_id,
        **fields,
    }


def test_discovery_maps_capabilities_and_keeps_active_on_demand_models() -> None:
    client = boto3.client("bedrock", **FAKE)
    with Stubber(client) as stub:
        stub.add_response(
            "list_foundation_models",
            {
                "modelSummaries": [
                    summary(
                        "anthropic.claude-sonnet",
                        modelName="Claude",
                        providerName="Anthropic",
                        inputModalities=["TEXT", "IMAGE"],
                        outputModalities=["TEXT"],
                        responseStreamingSupported=True,
                        inferenceTypesSupported=["ON_DEMAND"],
                        modelLifecycle={"status": "ACTIVE"},
                    ),
                    summary(
                        "amazon.titan-embed-text-v2:0",
                        inputModalities=["TEXT"],
                        outputModalities=["EMBEDDING"],
                        inferenceTypesSupported=["ON_DEMAND"],
                        modelLifecycle={"status": "ACTIVE"},
                    ),
                    summary(
                        "old.model",
                        inferenceTypesSupported=["ON_DEMAND"],
                        modelLifecycle={"status": "LEGACY"},
                    ),
                    summary("provisioned.only", inferenceTypesSupported=["PROVISIONED"]),
                ]
            },
        )
        models = bedrock.list_foundation_models("eu-central-1", client)
    assert [
        (m["model_id"], m["kind"], m["supports_vision"], m["supports_streaming"]) for m in models
    ] == [
        ("anthropic.claude-sonnet", "llm", True, True),
        ("amazon.titan-embed-text-v2:0", "embedding", False, False),
    ]


def test_region_is_validated_and_passed_to_litellm() -> None:
    assert bedrock.region_of(None) == "us-east-1"
    assert bedrock.region_of({"region": "eu-west-1"}) == "eu-west-1"
    with pytest.raises(ValueError, match="region"):
        bedrock.region_of({"region": "eu-west-1; rm"})
    provider = LiteLLMProvider(
        kind="bedrock",
        model="anthropic.claude-sonnet",
        base_url=None,
        api_key=None,
        timeout=30,
        settings={"region": "eu-central-1"},
    )
    arguments = provider._arguments(
        ChatRequest(messages=[{"role": "user", "content": "hi"}], max_tokens=8), stream=False
    )
    assert arguments["model"] == "bedrock/anthropic.claude-sonnet"
    assert arguments["aws_region_name"] == "eu-central-1"
    assert "api_key" not in arguments  # the AWS default credential chain (IAM role) is used
