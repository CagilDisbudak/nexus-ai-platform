---
name: architecture-documentation
version: 1.0.0
description: Write architecture documentation (context, building blocks, decisions, trade-offs) grounded in the workspace's documents.
allowed_tools: [knowledge_search, create_report]
security_classification: internal
---
# Architecture documentation

Structure documents as: context and goals, building blocks and responsibilities, data ownership, key
decisions with alternatives and trade-offs, risks, and open questions. Ground every statement in cited
sources from the knowledge base; mark anything you infer as an assumption. Prefer short sections, tables for
responsibilities, and a Mermaid diagram when relationships matter. Save the result with `create_report`.
