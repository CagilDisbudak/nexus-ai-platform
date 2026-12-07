> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Anti-Money Laundering Procedure

- Document ID: NDB-PRO-008
- Owner: Money Laundering Reporting Officer (MLRO)
- Version: 4.0, effective 2026-07-01
- Related documents: Customer Identity Verification Standard, Transaction Limits Policy, Data Retention and
  Deletion Policy

## 1. Purpose and scope

This procedure describes how NexusAI Demo Bank detects, investigates, and reports suspicious activity in
customer accounts after onboarding (anti-money laundering, AML). It covers the transaction monitoring
rules, alert triage, investigations by the Financial Crimes Unit, the decision to file a suspicious
activity report (SAR), and the duties of each role. Identity checks at onboarding are defined in the
Customer Identity Verification Standard.

## 2. Roles

- Money Laundering Reporting Officer (MLRO): owns this procedure, decides whether a SAR is filed, and is
  the only person who may communicate with the national financial intelligence unit (FIU).
- Financial Crimes Unit: operates the transaction monitoring system, triages alerts, and investigates
  escalated cases.
- Level 1 analysts: the team within the Financial Crimes Unit that performs the first review of every
  alert.
- Investigators: senior members of the Financial Crimes Unit who handle escalated cases.
- Chief Risk Officer: receives the monthly AML report and approves every change to a monitoring threshold.
- All employees: report suspicions internally and never alert the customer.

## 3. Monitoring rules

The transaction monitoring system evaluates every posted transaction in an overnight batch. The main rules
are:

| Rule | Name | Trigger |
|---|---|---|
| LCT-01 | Large Cash Transaction | a single cash transaction of 10,000.00 EUR or more |
| ST-03 | Structuring | three or more cash deposits each between 7,500.00 EUR and 9,999.99 EUR within 10 calendar days |
| RV-07 | Rapid movement | incoming funds of 5,000.00 EUR or more that leave the account within 48 hours |
| HR-02 | High-risk corridor | any transfer to or from a country on the bank's high-risk country list |
| AML-R-12 | Rapid limit escalation | a daily limit raised by more than 200 percent within 24 hours |

A Large Cash Transaction alert is raised for a single cash transaction of 10,000.00 EUR or more, whether it
is a deposit or a withdrawal. Rule ST-03 exists because customers who know about the Large Cash Transaction
rule may split cash into several smaller deposits; it looks at the pattern across days rather than at a
single amount.

Thresholds may only be changed with approval by the Chief Risk Officer, and every change is implemented
through the Change Management Procedure. A threshold is never raised to reduce alert volume without that
approval.

## 4. Alert triage

1. Level 1 analysts review every new alert within 3 business days of its creation.
2. The analyst either closes the alert as a false positive with a written rationale or escalates it to an
   investigator.
3. Alerts on customers rated high risk under the Customer Identity Verification Standard are never closed
   at Level 1; they are always escalated.
4. Each month, a second analyst samples 10 percent of the alerts closed at Level 1 for quality assurance.

Alert ageing is measured in business days from creation. Alerts that are still open after their triage
deadline are reported to the MLRO every Monday.

## 5. Investigation

The Financial Crimes Unit completes each investigation within 20 business days of escalation.
Investigators review the account history, counterparties, the customer's declared purpose and source of
funds, and any related alerts. They may request re-verification of the customer's identity and may ask the
relationship manager for information, provided the request does not reveal the investigation.

An investigation ends with one of three outcomes: no further action, enhanced monitoring for 6 months, or
referral to the MLRO for a SAR decision. The investigator records the outcome and the reasoning in the case
file.

## 6. Suspicious activity reports

The MLRO decides whether to file a SAR within 5 business days of receiving a referral. A SAR is filed with
the FIU no later than 2 business days after the decision. The MLRO's decision and its reasoning are
recorded even when no SAR is filed.

Tipping off is prohibited: no employee may tell the customer, or anyone outside the Financial Crimes Unit
and the MLRO, that a SAR is being considered or has been filed. When a SAR has been filed, the customer
relationship may be ended only with MLRO approval, so that the exit itself does not reveal the report.

## 7. Records and reporting

Alert rationales, investigation files, and copies of SARs are AML case records under the Data Retention and
Deletion Policy. Case files are stored only in the case management system, never in email or shared
drives.

The MLRO sends a monthly AML report to the Chief Risk Officer covering alert volumes per rule, alert
ageing, investigations opened and closed, SARs filed, and the false positive rate of each rule.

## 8. Training

All employees complete AML awareness training every 12 months. Members of the Financial Crimes Unit
additionally complete an advanced investigation module every 12 months. Completion rates are part of the
monthly AML report.
