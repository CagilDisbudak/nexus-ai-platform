"""Bedrock embeddings without AWS credentials (Phase 10 AC1)."""

from __future__ import annotations

import io
import json

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from nexus_knowledge.embeddings import BedrockEmbedder, EmbeddingError

FAKE = {
    "aws_access_key_id": "testing",
    "aws_secret_access_key": "testing",
    "region_name": "us-east-1",
}
MODEL = "amazon.titan-embed-text-v2:0"


def response(vector: list[float]) -> dict[str, object]:
    body = json.dumps({"embedding": vector, "inputTextTokenCount": 3}).encode()
    return {"body": StreamingBody(io.BytesIO(body), len(body)), "contentType": "application/json"}


def test_titan_embeddings_request_and_validation() -> None:
    client = boto3.client("bedrock-runtime", **FAKE)
    with Stubber(client) as stub:
        stub.add_response(
            "invoke_model",
            response([0.5] * 256),
            {
                "modelId": MODEL,
                "contentType": "application/json",
                "accept": "application/json",
                "body": json.dumps(
                    {"inputText": "refund policy", "dimensions": 256, "normalize": True}
                ),
            },
        )
        stub.add_response("invoke_model", response([0.5] * 3))
        embedder = BedrockEmbedder(MODEL, region="us-east-1", dimension=256, client=client)
        assert embedder.embed_query("refund policy") == [0.5] * 256
        with pytest.raises(EmbeddingError, match="unexpected size"):
            embedder.embed_query("short")
    with pytest.raises(EmbeddingError, match="dimensions"):
        BedrockEmbedder(MODEL, region="us-east-1", dimension=300, client=client)
