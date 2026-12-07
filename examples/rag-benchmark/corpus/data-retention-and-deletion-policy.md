> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Data Retention and Deletion Policy

- Document ID: NDB-POL-009
- Owner: Data Protection Officer
- Version: 3.0, effective 2026-04-01
- Related documents: Vendor Risk Management Policy

## 1. Purpose and scope

This policy defines how long NexusAI Demo Bank keeps each type of record, how records are deleted when their
retention period ends, and how a legal hold suspends deletion. It applies to records in every format and
location, including databases, file storage, email, backups, and records that vendors hold on the bank's
behalf.

## 2. Principles

- Records are kept for as long as the retention schedule requires and no longer.
- Each retention period starts at the trigger event named in the schedule.
- When a record falls into more than one category, the longest retention period applies.
- Records that contain personal data are accessible only to the roles that need them for the purpose for
  which they were collected.
- A legal hold always takes precedence over the retention schedule.

## 3. Retention schedule

- Customer transaction records are retained for 8 years from the end of the calendar year in which the
  transaction was posted.
- KYC records are retained for 7 years after the end of the customer relationship.
- AML case records, including alert rationales, investigation files, and copies of suspicious activity
  reports, are retained for 5 years after case closure.
- Security audit records are retained for 10 years from creation. Security audit records are append-only
  records of security-relevant state changes written by applications and administrative tools.
- Access logs, which record authentication events, are retained for 1 year.
- Application logs are retained for 90 days.
- Incident records are retained for 5 years after the incident is closed.
- Change records are retained for 3 years after the change is closed.
- Third-party due diligence records are retained for 6 years after the end of the vendor contract.
- Customer call recordings are retained for 2 years.
- Backups are retained for 35 days; expired backup sets are overwritten.

Data owners classify each new record type before it goes into production. A record type without a
classification may not be stored in a production system. Changes to the retention schedule require
approval by the Data Protection Officer and the Chief Risk Officer.

## 4. Deletion

Records are deleted or irreversibly anonymized within 30 days after their retention period ends. Automated
deletion jobs run monthly. Each run produces a deletion certificate on form DR-05, which lists the record
types, the number of records, and the date range deleted; the data owner signs form DR-05, and it is filed
with the Data Protection Officer.

Physical media that held confidential records are destroyed by an approved disposal provider, and the
provider's destruction certificate is attached to form DR-05. Deletion from backups happens when the backup
set expires; restored backups are re-checked against the schedule before use.

Customer requests to erase personal data are decided within one month. Records that are still within a
mandatory retention period are restricted rather than deleted: they are removed from operational systems
and kept only in the archive until their retention period ends.

## 5. Legal hold

A legal hold is placed when litigation, a regulatory investigation, or an internal investigation is
reasonably anticipated. Only the Legal Counsel can place or release a legal hold.

- A legal hold suspends the deletion of every record in its scope, including backups and records held by
  vendors, regardless of the retention schedule.
- Record custodians are notified within 2 business days and must confirm in writing that deletion jobs for
  the affected records have been stopped.
- The Legal Counsel reviews every active legal hold every 6 months.
- When a hold is released, normal retention resumes, and records whose retention period has already ended
  are deleted within 30 days.

## 6. Records held by vendors

Vendors that store records for the bank must apply this schedule and must certify deletion at the end of
the contract. The certification is collected and tracked as described in the Vendor Risk Management Policy.

## 7. Roles

- Data Protection Officer: owns this policy, approves changes to the schedule together with the Chief Risk
  Officer, and keeps the signed DR-05 forms.
- Legal Counsel: places, reviews, and releases legal holds.
- Data owners: classify record types, approve deletion runs, and sign form DR-05.
- Record custodians: operate the systems that store records and run the deletion jobs.
- Internal audit: tests compliance with this policy every year.
