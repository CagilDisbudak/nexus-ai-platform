> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Change Management Procedure

- Document ID: NDB-PRO-011
- Owner: Head of IT Operations
- Version: 2.9, effective 2026-03-01
- Related documents: Incident Response Runbook, Secure Software Development Standard, Data Retention and
  Deletion Policy

## 1. Purpose and scope

This procedure governs every change to the production systems, infrastructure, and configuration of
NexusAI Demo Bank. It ensures that changes are assessed, approved, scheduled, and reviewed so that they do
not cause avoidable outages. Every change is recorded as a change record with an identifier of the form
CHG-YYYY-NNNNN. Build and release approvals inside the delivery pipeline are defined in the Secure Software
Development Standard; this procedure governs the approval to deploy to production.

## 2. Change types

### Standard changes

Standard changes are pre-approved, low-risk, repeatable changes listed in the standard change catalog, for
example certificate renewals, scaling within approved capacity, and routine operating system patching.
Standard changes need no review by the Change Advisory Board (CAB), but each one is still recorded. A
change type is added to the catalog only after three successful normal changes of that type and approval by
the CAB.

### Normal changes

Every change that is neither a standard change nor an emergency change is a normal change. Normal changes
must be submitted at least 5 business days before the CAB meeting at which they are reviewed. Each normal
change needs a risk assessment, an implementation plan, test evidence, a backout plan, and approval by the
change owner's manager before it is presented to the CAB.

### Emergency changes

Emergency changes restore a failed service or close an actively exploited vulnerability when the fix cannot
wait for the next CAB meeting. They are approved by the Emergency Change Advisory Board (ECAB), which
consists of the on-call Change Manager, the Head of IT Operations or a deputy, and, for security changes, a
representative of the Security Operations Center (SOC). ECAB approval may be given by phone or chat and is
documented in the change record within 1 business day. Every emergency change is reviewed retrospectively
at the next scheduled CAB meeting.

## 3. Change Advisory Board (CAB)

- The CAB meets every Wednesday at 14:00 UTC.
- Members are the Change Manager (chair), the Head of IT Operations, representatives of the application
  teams, a SOC representative, and a delegate of the Chief Risk Officer.
- The meeting is quorate when the chair and at least three voting members are present.
- For each change, the CAB decides to approve, approve with conditions, reject, or defer, and the decision
  is recorded in the change record.
- Changes that affect payments, customer accounts, or risk parameters are presented by the change owner in
  person.

## 4. Risk assessment

Every normal change is rated low, medium, or high risk based on the number of affected customers, the
complexity of the change, the quality of the test evidence, and the availability of a tested backout plan.
High-risk changes are implemented only in the maintenance window between 22:00 and 05:00 UTC, require a
rehearsal in a production-like environment, and need a second implementer who checks each step.

## 5. Change freeze

An annual change freeze applies from 15 December to 5 January. During the freeze, only emergency changes and
standard changes marked as freeze-exempt in the catalog may be implemented. A further freeze applies to core
banking systems during the last 2 business days of each month, when month-end processing runs.

Requests to implement a normal change during a freeze require approval by the Head of IT Operations and the
delegate of the Chief Risk Officer, and the request must state why the change cannot wait.

## 6. Implementation and review

- Changes are implemented only within their approved window and only by the people named in the change
  record.
- If the implementation deviates from the plan, the implementer stops and either backs out the change or
  obtains approval for the deviation from the Change Manager.
- A failed change is backed out, and a post-implementation review is completed within 3 business days.
- The Change Manager reports the monthly change success rate, the number of emergency changes, and the
  number of failed changes to the Head of IT Operations.
- Change records are retained according to the Data Retention and Deletion Policy.

## 7. Roles

- Change Manager: runs the process, chairs the CAB, and approves deviations during implementation.
- Change owner: prepares the change record and is accountable for the change.
- Change Advisory Board (CAB): reviews and decides on normal changes.
- Emergency Change Advisory Board (ECAB): approves emergency changes.
- Head of IT Operations: owns this procedure and approves normal changes during a freeze.
