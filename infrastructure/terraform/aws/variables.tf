variable "region" {
  description = "AWS region with Bedrock (and AgentCore, if used)."
  type        = string
  default     = "us-east-1"
}

variable "name_prefix" {
  description = "Prefix of every resource name."
  type        = string
  default     = "nexusai"
}

variable "trusted_principal_arn" {
  description = "ARN allowed to assume the NexusAI role (for example the ECS task role or an EKS service account role)."
  type        = string
}

variable "bedrock_model_ids" {
  description = "Foundation models the gateway may invoke (least privilege: list them explicitly)."
  type        = list(string)
  default     = ["anthropic.claude-sonnet-4-5-20250929-v1:0", "amazon.titan-embed-text-v2:0"]
}

variable "agentcore_runtime_arns" {
  description = "AgentCore Runtime ARNs the agent engine may invoke (empty: no AgentCore access)."
  type        = list(string)
  default     = []
}

variable "agentcore_memory_arns" {
  description = "AgentCore Memory ARNs the agent engine may use (empty: no access)."
  type        = list(string)
  default     = []
}

variable "bedrock_agent_alias_arns" {
  description = "Bedrock Agent alias ARNs the agent engine may invoke (empty: no access)."
  type        = list(string)
  default     = []
}
