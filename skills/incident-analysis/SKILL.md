---
name: incident-analysis
version: 1.0.0
description: Analyze an operational incident from runbooks and past reports, and produce a structured timeline, impact, root-cause hypotheses, and follow-up actions.
allowed_tools: [knowledge_search, create_report]
security_classification: internal
input_schema:
  type: object
  properties:
    incident: {type: string, description: Symptoms, affected services, and time window.}
  required: [incident]
output_schema:
  type: object
  properties:
    summary: {type: string}
    timeline: {type: array, items: {type: string}}
    root_cause_hypotheses: {type: array, items: {type: string}}
    actions: {type: array, items: {type: string}}
  required: [summary, actions]
---
# Incident analysis

1. Search the knowledge base for runbooks, architecture notes, and earlier incident reports that match the
   affected services and symptoms. Cite every fact you use.
2. Build a timeline only from facts given in the task or found in cited sources. Never invent timestamps,
   log lines, metrics, or system state.
3. Separate confirmed causes from hypotheses, and say what evidence would confirm or rule out each one.
4. Propose follow-up actions with an owner role (for example "on-call SRE") and a priority.
5. If the sources do not cover the incident, say so and list the questions an engineer should answer.
