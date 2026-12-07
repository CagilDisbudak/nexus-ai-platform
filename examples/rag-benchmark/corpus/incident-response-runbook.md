> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Incident Response Runbook

- Document ID: NDB-RB-003
- Owner: Head of IT Operations
- Version: 6.3, effective 2026-10-01
- Related documents: Change Management Procedure, Data Retention and Deletion Policy

## 1. Purpose

This runbook tells on-call engineers, the Security Operations Center (SOC), and the incident roles what to
do when a production service of NexusAI Demo Bank is degraded or when a security event is confirmed. It
defines the severity levels, response timelines, roles, communication rules, and the post-incident review.
Other policies may assign a severity to specific events; the timelines below then apply to that severity.

## 2. Severity levels

### SEV-1: Critical

A customer-facing outage of payments, online banking, or the Banking API, or a confirmed breach of customer
data. A SEV-1 incident must be acknowledged within 5 minutes. An Incident Commander is assigned within 15
minutes, status updates are published every 30 minutes, and the Chief Risk Officer and the Data Protection
Officer are notified within 1 hour.

### SEV-2: High

A major degradation of a production service with a workaround available, or a security incident that has
been contained but is not yet resolved. A SEV-2 incident must be acknowledged within 15 minutes, and status
updates are published every 60 minutes until the incident is resolved.

### SEV-3: Medium

A partial degradation that affects a limited number of customers or internal users, with no data exposure.
SEV-3 incidents are acknowledged within 4 hours and resolved within 5 business days.

### SEV-4: Low

A minor defect or cosmetic issue without customer impact. SEV-4 incidents are handled during business
hours and acknowledged by the next business day.

The first responder sets the initial severity. The Incident Commander or the SOC may raise it at any time;
lowering a severity requires the Incident Commander's agreement and a note in the incident record.

## 3. On-call

- Each service has a primary and a secondary on-call engineer. The rotation changes every Monday at 09:00
  UTC, with a written handover of open incidents.
- If the primary on-call engineer does not acknowledge a page within 10 minutes, the page escalates
  automatically to the secondary on-call engineer, and after a further 10 minutes to the Head of IT
  Operations.
- On-call engineers must be online within 20 minutes of a SEV-1 or SEV-2 page.
- The SOC monitors security events 24 hours a day and pages the security on-call engineer for every
  confirmed security event.

## 4. Roles

- Incident Commander: leads the response, sets priorities, assigns tasks, and decides on escalation. The
  Incident Commander coordinates and does not debug.
- Communications Lead: writes status updates for customers and staff and keeps the Chief Risk Officer
  informed.
- Scribe: keeps the timeline of decisions and actions in the incident record.
- Subject matter experts: investigate and fix the affected systems.
- Security Operations Center (SOC): leads the investigation of security incidents and preserves evidence.
- Data Protection Officer: assesses personal data breaches and decides whether the data protection
  authority must be notified, which must happen within 72 hours of the bank becoming aware of the breach.

## 5. Response steps

1. Detect and acknowledge. Acknowledge the page within the timeline of the severity.
2. Assess. Confirm the impact and set the severity.
3. Open the incident. Create the incident record (identifier format INC-YYYY-NNNN) and the incident
   channel, and assign the Incident Commander and Scribe.
4. Contain. Stop the impact from spreading, for example by disabling a feature flag, failing over, or
   blocking a client. For security incidents, the SOC preserves evidence before any system is rebuilt.
5. Fix. A fix that needs a production change follows the emergency change path of the Change Management
   Procedure for SEV-1 and SEV-2 incidents, and the normal change path otherwise.
6. Recover and verify. Confirm with monitoring and, where possible, with affected users that the service
   has recovered.
7. Close. The Incident Commander closes the incident when the service is stable and the follow-up actions
   are recorded.

## 6. Communication

For SEV-1 and SEV-2 incidents, the Communications Lead updates the customer status page and the internal
incident channel at the update interval of the severity. Messages state the impact, the current status,
and the time of the next update, and never speculate about the cause. Only the Communications Lead
publishes external statements.

## 7. Post-incident review

A blameless post-incident review is completed within 10 business days for every SEV-1 and SEV-2 incident.
The review records the timeline, the contributing factors, what went well, and the follow-up actions. Every
action receives an owner and a due date and is tracked to closure. Incident records are retained according
to the Data Retention and Deletion Policy.

## 8. Exercises

Each on-call team runs a tabletop exercise at least twice a year, and the SOC runs a simulated security
incident every quarter. Findings from exercises are handled like post-incident review actions.
