> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Customer Identity Verification Standard

- Document ID: NDB-STD-021
- Owner: Head of Customer Due Diligence
- Version: 2.4, effective 2026-06-15
- Related documents: Anti-Money Laundering Procedure, Data Retention and Deletion Policy

## 1. Purpose and scope

This standard defines how NexusAI Demo Bank verifies the identity of its customers before an account is
opened and at regular intervals afterwards (know your customer, KYC). It sets the minimum document checks,
the treatment of business customers and their beneficial owners, the re-verification period for each risk
rating, and the escalation of screening matches. Monitoring of transactions after onboarding is covered by
the Anti-Money Laundering Procedure and is not repeated here.

## 2. Customer risk rating

Every customer receives a KYC risk rating of low, standard, or high at onboarding. The onboarding system
calculates the rating from the customer type, country of residence, expected account activity, product set,
and screening results. A Customer Due Diligence analyst may raise a rating at any time; lowering a rating
requires approval by the Head of Customer Due Diligence.

Politically exposed persons (PEPs), their family members, and their close associates are always rated
high. Opening an account for a PEP requires approval by the Chief Risk Officer in addition to the Head of
Customer Due Diligence.

## 3. Identity checks for personal customers

Before an account is opened, all of the following checks must pass:

1. Identity document. A valid government-issued photo identity document is captured and checked for
   security features, consistency of the machine-readable zone, and expiry. The document must remain valid
   for at least 45 days after the check.
2. Liveness and face match. The applicant completes a remote liveness check, and the face is matched
   against the document photo. After 3 failed liveness attempts, the application is routed to manual review
   by a Customer Due Diligence analyst; it is never rejected automatically.
3. Proof of address. A utility bill, bank statement, or official letter issued within the last 90 days
   confirms the residential address.
4. Screening. Name, date of birth, and nationality are screened against sanctions lists, PEP lists, and
   adverse media sources.

An onboarding application that has not completed all checks within 21 calendar days expires, and the
applicant must start again.

## 4. Business customers and beneficial owners

For business customers, the bank verifies the legal entity and the people who own or control it:

- A registration extract, not older than 30 days, confirms the entity's legal name, registration number,
  registered address, and authorized signatories.
- Every natural person who directly or indirectly holds 25 percent or more of the shares or voting rights
  is a beneficial owner and must be verified with the personal checks in section 3.
- Where no natural person reaches that threshold, the senior managing official is verified instead.
- The customer declares its ownership structure on form KYC-02, the Beneficial Ownership Declaration,
  signed by an authorized signatory. A new form KYC-02 is required whenever the ownership changes.

A business account is not opened until every beneficial owner has passed verification. Identity
verification never changes an account's daily limit; new accounts receive the default limit set by the
Transaction Limits Policy.

## 5. Screening matches and escalation

A potential sanctions match found during identity verification is escalated to the Financial Crimes Unit,
and onboarding is paused until the unit clears or confirms the match. Staff must not tell the applicant why
onboarding is paused. A confirmed sanctions match ends the application, and the account is never opened.

Potential PEP matches and adverse media findings are reviewed by a Customer Due Diligence analyst within 2
business days. A confirmed PEP or a relevant adverse media finding raises the risk rating to high.

## 6. Periodic re-verification

Identity documents and customer information are re-verified on a fixed cycle that depends on the risk
rating:

- Low-risk customers: re-verification every 60 months.
- Standard-risk customers: re-verification every 36 months.
- High-risk customers: re-verification every 12 months, including fresh proof of address and a renewed
  source-of-funds statement.

Re-verification is also triggered immediately when an identity document expires, when the customer changes
name or nationality, or when the Financial Crimes Unit requests it. A customer who does not respond to a
re-verification request within 60 days is restricted to incoming payments until the review is complete.

## 7. Records and access

The onboarding system stores the captured documents, check results, screening results, the history of risk
ratings, and form KYC-02 for business customers. These records are KYC records under the Data Retention and
Deletion Policy. Access to stored identity documents is limited to Customer Due Diligence staff, the
Financial Crimes Unit, and internal audit, and every access is logged.

Copies of identity documents are never sent by email or stored outside the onboarding system. Images
captured during failed liveness attempts are kept with the application so that the manual review can use
them.

## 8. Quality assurance

Each month, a second Customer Due Diligence analyst re-performs the checks on a sample of 5 percent of the
accounts opened in the previous month. Errors are recorded, corrected, and reported to the Head of Customer
Due Diligence, who includes the error rate in the quarterly report to the Chief Risk Officer.

## 9. Roles

- Head of Customer Due Diligence: owns this standard and approves rating downgrades and high-risk
  onboarding.
- Customer Due Diligence analysts: perform manual reviews, screening reviews, and quality assurance.
- Chief Risk Officer: approves accounts for politically exposed persons.
- Financial Crimes Unit: resolves potential sanctions matches and may request re-verification.
- Money Laundering Reporting Officer (MLRO): receives a monthly summary of paused and rejected
  onboarding applications.
