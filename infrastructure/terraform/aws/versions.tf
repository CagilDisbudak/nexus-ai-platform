# NexusAI optional AWS integration (ADR-0043). Templates only: NexusAI never runs `terraform apply`.
# Review, then apply yourself in your own account; see docs/cloud/aws.md for cost and cleanup.
terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region
}
