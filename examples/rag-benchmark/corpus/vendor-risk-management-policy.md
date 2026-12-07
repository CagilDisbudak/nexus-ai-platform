> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Vendor Risk Management Policy

- Document ID: NDB-POL-019
- Owner: Chief Risk Officer
- Version: 2.2, effective 2026-02-01
- Related documents: Authentication and Password Standard, Data Retention and Deletion Policy

## 1. Purpose and scope

This policy governs how NexusAI Demo Bank selects, approves, monitors, and exits third parties (vendors)
that provide services, software, or staff to the bank. It covers vendor tiering, due diligence before
onboarding, onboarding approval, periodic reassessment, incident notification, access by vendor personnel,
and the exit from a vendor relationship. It applies to every vendor contract, regardless of its value.

## 2. Vendor tiers

Every vendor is assigned to one of three tiers before a contract is signed:

- Tier 1 (critical): vendors that store or process customer data or that support a critical banking
  service, such as hosting providers, payment processors, and core banking software suppliers.
- Tier 2 (important): vendors with access to internal data that is not customer data, or that support an
  important but non-critical service.
- Tier 3 (standard): vendors with no access to bank data or bank systems, such as office suppliers.

The Vendor Risk team assigns the tier from the answers on form VRM-01, the Vendor Risk Questionnaire, which
the business owner completes with the vendor. The tier is reassessed whenever the scope of the service
changes.

## 3. Due diligence and onboarding approval

Before onboarding, the Vendor Risk team assesses the vendor's information security, financial stability,
business continuity, data protection, concentration risk, and use of subcontractors. The depth of the
assessment follows the tier.

Onboarding approval depends on the tier:

- Tier 1 vendors require approval by the Chief Risk Officer after a review by the Vendor Risk Committee.
- Tier 2 vendors require approval by the Vendor Risk Committee.
- Tier 3 vendors require approval by the Head of Procurement.

No contract may be signed and no bank data may be shared before the required approval is recorded. Every
Tier 1 and Tier 2 contract must include a right to audit, an incident notification clause, the permitted
data locations, the deletion of bank data at the end of the contract, and the bank's approval of
subcontractors.

## 4. Ongoing assessments

- Tier 1 vendors are reassessed every 12 months, including an on-site or remote audit.
- Tier 2 vendors are reassessed every 24 months with an updated questionnaire.
- Tier 3 vendors are reassessed at contract renewal.

Findings rated high must be remediated by the vendor within 60 days, and the business owner tracks the
remediation. A Tier 1 vendor with an overdue high finding is reported to the Chief Risk Officer, who decides
whether the relationship continues.

## 5. Incident notification

Tier 1 vendors must notify the bank of any security incident affecting bank data or services within 24
hours of discovery. Tier 2 vendors must notify the bank within 72 hours of discovery. Notifications go to the
Security Operations Center (SOC), which decides whether the Incident Response Runbook is invoked and informs
the business owner.

## 6. Access by vendor personnel

Vendor personnel receive named accounts; shared accounts are prohibited. Vendor personnel who administer
bank systems remotely are treated as privileged users under the Authentication and Password Standard, and
their sessions are recorded. Vendor access is reviewed every quarter by the business owner and is removed
within 1 business day after the engagement ends.

## 7. Records and exit

Assessment reports, questionnaires, approvals, and remediation evidence are third-party due diligence
records under the Data Retention and Deletion Policy. Every Tier 1 vendor must have a documented exit plan
that describes how the service would be moved to another provider or back in-house, and the plan is tested
every 2 years.

At the end of a contract, the vendor returns or deletes all bank data and certifies the deletion within 30
days. The business owner confirms that all vendor accounts have been removed.

## 8. Roles

- Chief Risk Officer: owns this policy and approves Tier 1 vendors.
- Vendor Risk Committee: meets monthly, reviews Tier 1 vendors, and approves Tier 2 vendors.
- Vendor Risk team: assigns tiers and performs assessments.
- Head of Procurement: approves Tier 3 vendors and maintains the vendor register.
- Business owner: accountable for the vendor relationship, the remediation of findings, and access
  reviews.
- Security Operations Center (SOC): receives vendor incident notifications.
