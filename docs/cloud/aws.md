# AWS integration (optional)

NexusAI runs fully without AWS. Every AWS integration below is **off by default**. None of them is created or
deployed automatically: NexusAI never provisions billable resources (AWS-005). Credentials always come from the AWS
default credential chain, preferably an IAM role; NexusAI stores no AWS access keys.

## Status

| Integration | Where | Verification |
|---|---|---|
| Bedrock chat models (invoke, streaming, tools through LiteLLM; usage and cost tracking by the gateway) | LLM gateway, provider kind `bedrock` | **Untested** against AWS; region and authentication arguments unit-tested |
| Bedrock model discovery and capability mapping (`ListFoundationModels`) | LLM gateway | **Untested** against AWS; request and mapping tested with botocore's Stubber |
| Bedrock embeddings (Titan Text Embeddings v2) | Knowledge engine, `NEXUS_KNOWLEDGE_EMBEDDING_BACKEND=bedrock` | **Untested** against AWS; request and validation tested with the Stubber |
| Bedrock Agents adapter (`InvokeAgent`) | Agent engine, `nexus_agents.aws.BedrockAgents` (library, not wired into the UI) | **Untested** against AWS; unit-tested with a fake client |
| AgentCore Runtime (`InvokeAgentRuntime`, sessions, W3C trace context propagation) | Agent engine, `nexus_agents.aws.AgentCoreRuntime` (library) | **Untested** against AWS; tested with the Stubber |
| AgentCore Memory (`CreateEvent`, `RetrieveMemoryRecords`) | Agent engine, `nexus_agents.aws.AgentCoreMemory` (library) | **Untested** against AWS; tested with the Stubber |
| AgentCore Observability (trace correlation) | `traceParent` passed on every runtime invocation | **Untested** against AWS |
| AgentCore Gateway (tool exposure) and Identity (inbound/outbound auth) | — | **Not implemented**: documented as next steps; NexusAI's MCP hub and approval center remain the tool boundary |
| IAM (least privilege) | `infrastructure/terraform/aws` | **Untested**: templates are not applied, and `terraform validate` was not run (Terraform is not installed on the development machine) |

## Setup

1. **IAM.** Review `infrastructure/terraform/aws`. It creates one role that may only:
   - invoke the listed models;
   - list foundation models;
   - use the listed AgentCore runtimes and memories and Bedrock Agent aliases.

   Apply it yourself (`terraform init && terraform plan && terraform apply`) and attach the role to the NexusAI
   containers through your runtime: ECS task role, EKS Pod Identity or IRSA, or an instance profile.
2. **Model access.** In the Bedrock console, request access to the models you listed.
3. **Gateway.** Under **Model providers → Add provider**, choose *Amazon Bedrock*:
   - set `settings.region`;
   - leave the credential empty to use the IAM role, or paste a Bedrock API key;
   - discover models and add aliases.

   Data classification: Bedrock providers default to `internal`, so confidential and restricted workspaces are never
   routed to them unless an administrator raises the limit.
4. **Embeddings (optional).** Set:
   - `NEXUS_KNOWLEDGE_EMBEDDING_BACKEND=bedrock`;
   - `NEXUS_KNOWLEDGE_EMBEDDING_MODEL=amazon.titan-embed-text-v2:0`;
   - `NEXUS_KNOWLEDGE_BEDROCK_REGION`.

   Document and query text is then sent to AWS. Workspaces classified above `NEXUS_KNOWLEDGE_BEDROCK_MAX_CLASSIFICATION`
   (default `internal`) are refused by the knowledge engine. Existing knowledge bases must be re-indexed, because the
   vectors live in a new collection per backend and model.
5. **AgentCore and Bedrock Agents.** Construct the adapters with your region and resource ARNs (see their
   docstrings). They are library-level integrations in this release.

## Cost

- **Bedrock:** billed per input and output token by model (on-demand pricing). The gateway records tokens and cost
  per request; set budgets before enabling a Bedrock provider. Titan embeddings are billed per input token; indexing
  a large corpus is a one-off cost per re-index.
- **AgentCore:**
  - Runtime is billed by compute and memory while sessions are active.
  - Memory is billed per event and stored record.
  - Check the current AWS pricing pages for your region.
- **IAM:** no charge.

## Cleanup

1. Remove the Bedrock providers in NexusAI.
2. Set `NEXUS_KNOWLEDGE_EMBEDDING_BACKEND` back to `fastembed` and re-index.
3. Run `terraform destroy` in `infrastructure/terraform/aws`.
4. Delete AgentCore runtimes and memories, and Bedrock Agents, that you created outside NexusAI.
