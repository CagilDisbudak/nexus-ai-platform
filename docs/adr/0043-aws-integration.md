# ADR-0043: Optional AWS integration (Bedrock, Bedrock Agents, AgentCore)

- Status: Accepted
- Date: 2026-12-07

## Context

The AWS requirements:

- AWS-001: AWS is optional and uses official SDKs.
- AWS-002: Bedrock models, embeddings, and discovery.
- AWS-003: an optional Bedrock Agents adapter.
- AWS-004: AgentCore.
- AWS-005: no automatic billable resources, least-privilege IAM, and documented cost and cleanup.

There is no AWS account available for verification.

## Decision

**Bedrock chat** stays behind the LLM gateway through LiteLLM:

- Authentication: a Bedrock API key as the provider credential, or the AWS default chain (IAM role).
- The region comes from provider settings.
- Model discovery uses boto3 `ListFoundationModels` with capability mapping, falling back to LiteLLM's catalog.

**Bedrock embeddings** (Titan v2) are a knowledge-engine backend chosen per deployment. Workspaces above a configured
classification are refused, because text leaves the deployment.

**Agent integrations.** Bedrock Agents, AgentCore Runtime, and AgentCore Memory are boto3 adapters in
`nexus_agents/aws.py`, separate from the LangGraph engine. Runtime invocations pass the W3C `traceparent`.

**IAM.** Least-privilege templates live in `infrastructure/terraform/aws` and are never applied by NexusAI.

**Tests.** Every adapter is tested without AWS credentials, using botocore's Stubber, which validates requests
against the real API models.

## Consequences

- Each integration has an explicit tested or untested status ([docs/cloud/aws.md](../cloud/aws.md)).

## Trade-offs

- AgentCore Gateway and Identity are not implemented. The MCP hub and the approval center remain the tool boundary.
- The adapters are not wired into the agent builder UI.
