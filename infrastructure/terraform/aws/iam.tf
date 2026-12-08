# One role for the NexusAI services that call AWS. Only invoke/read actions on listed resources; no create/delete.

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "AWS"
      identifiers = [var.trusted_principal_arn]
    }
  }
}

resource "aws_iam_role" "nexus" {
  name               = "${var.name_prefix}-ai"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

data "aws_iam_policy_document" "bedrock" {
  statement {
    sid       = "InvokeListedModels"
    actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [for id in var.bedrock_model_ids : "arn:aws:bedrock:${var.region}::foundation-model/${id}"]
  }
  statement {
    sid       = "DiscoverModels"
    actions   = ["bedrock:ListFoundationModels", "bedrock:GetFoundationModel"]
    resources = ["*"] # list operations do not support resource-level permissions
  }
}

resource "aws_iam_role_policy" "bedrock" {
  name   = "bedrock-invoke"
  role   = aws_iam_role.nexus.id
  policy = data.aws_iam_policy_document.bedrock.json
}

data "aws_iam_policy_document" "agents" {
  dynamic "statement" {
    for_each = length(var.agentcore_runtime_arns) > 0 ? [1] : []
    content {
      sid       = "InvokeAgentCoreRuntimes"
      actions   = ["bedrock-agentcore:InvokeAgentRuntime"]
      resources = concat(var.agentcore_runtime_arns, [for arn in var.agentcore_runtime_arns : "${arn}/*"])
    }
  }
  dynamic "statement" {
    for_each = length(var.agentcore_memory_arns) > 0 ? [1] : []
    content {
      sid       = "UseAgentCoreMemory"
      actions   = ["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents", "bedrock-agentcore:RetrieveMemoryRecords"]
      resources = var.agentcore_memory_arns
    }
  }
  dynamic "statement" {
    for_each = length(var.bedrock_agent_alias_arns) > 0 ? [1] : []
    content {
      sid       = "InvokeBedrockAgents"
      actions   = ["bedrock:InvokeAgent"]
      resources = var.bedrock_agent_alias_arns
    }
  }
  # Keeps the document valid when no agent integration is enabled.
  statement {
    sid       = "NoOp"
    actions   = ["bedrock:ListFoundationModels"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "agents" {
  name   = "agent-integrations"
  role   = aws_iam_role.nexus.id
  policy = data.aws_iam_policy_document.agents.json
}

output "role_arn" {
  description = "Role for the gateway, knowledge engine, and agent engine (attach through your runtime's identity)."
  value       = aws_iam_role.nexus.arn
}
