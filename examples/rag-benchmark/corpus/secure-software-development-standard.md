> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Secure Software Development Standard

- Document ID: NDB-STD-024
- Owner: Head of Application Security
- Version: 3.3, effective 2026-07-15
- Related documents: API Security Guidelines, Change Management Procedure, Incident Response Runbook

## 1. Purpose and scope

This standard applies to all software that is developed or configured by or for NexusAI Demo Bank,
including the Banking API, internal tools, and infrastructure code. It defines the controls that every
team applies from design to release. Each control has an identifier of the form SSD-NN, which pull request
templates and audit evidence refer to.

## 2. Controls

### SSD-01 Threat modeling

New services and significant design changes receive a threat model before implementation starts. The
threat model is reviewed by Application Security and updated when the design changes.

### SSD-02 Branch protection

The main branch of every repository is protected: direct pushes and force pushes are disabled, every change
arrives through a pull request, and all required status checks must pass before merging.

### SSD-03 Code review

Every pull request needs at least one approving review from a person other than the author. Changes that
touch authentication, authorization, payments, or transaction limits require two approving reviews, and at
least one reviewer must belong to the team that owns the service. Reviewers check the change against the
API Security Guidelines where an API is affected.

### SSD-04 Static analysis

Static application security testing (SAST) runs on every pull request. Critical findings must be remediated
within 7 calendar days, high findings within 30 calendar days, and medium findings within 90 calendar days.
A finding may be marked as a false positive only with a written rationale approved by Application Security.

### SSD-05 Secrets handling

Secrets such as passwords, API keys, private keys, and tokens are never stored in source code, in
configuration files kept in repositories, in container images, or in build logs. Secrets are kept in the
central secrets vault and injected at runtime. Secret scanning runs before every commit on developer
machines and again on the server for every push.

### SSD-06 Leaked secrets

A secret found in a source repository, build log, or container image is handled as a SEV-2 security
incident: the Security Operations Center (SOC) is notified immediately, and the secret is revoked and
rotated within 4 hours. Removing the secret from the Git history is not a substitute for rotation.

### SSD-07 Security tests

Every security requirement, including authorization, input validation, and audit recording, is covered by
automated tests. The full test suite must pass before a pull request is merged; skipped or disabled
security tests block the merge.

### SSD-08 Validation and encoding

Input validation and output encoding follow the API Security Guidelines. Business rules are enforced in
the service layer, never only in the user interface.

### SSD-09 Dependency scanning

Every build scans third-party dependencies for known vulnerabilities and license issues. Builds fail on
dependencies with known critical vulnerabilities. The Head of Application Security may approve an exception
for at most 30 days when no fixed version exists. A software bill of materials (SBOM) is produced for every
release.

### SSD-10 Release approval

Production releases are approved by the Release Manager after verifying that all required checks passed,
that every included pull request was reviewed under SSD-03, and that a change record exists. Deployment to
production then follows the Change Management Procedure.

### SSD-11 Logging and audit

Applications never write secrets or unmasked personal data to logs. Security-relevant state changes write
an audit event in the same database transaction as the change itself, so that a change cannot succeed
without its audit record.

### SSD-12 Training

Developers complete secure coding training every 12 months and before they receive merge rights to a
repository that handles customer data.

## 3. Exceptions

An exception to a control requires a written risk assessment, compensating controls, and approval by the
Head of Application Security. Exceptions are time-limited, listed in the monthly security report, and
re-approved before they expire.

## 4. Roles

- Head of Application Security: owns this standard, approves exceptions, and reviews threat models.
- Release Manager: approves production releases under SSD-10.
- Engineering managers: ensure that their teams apply the controls and complete training.
- Security Operations Center (SOC): handles leaked secrets and security incidents reported by teams.
