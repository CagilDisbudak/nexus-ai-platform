> Synthetic demonstration content. NexusAI Demo Bank is a fictional bank. This document was written for NexusAI demonstrations and tests and describes no real organization, person, or regulator.

# Authentication and Password Standard

- Document ID: NDB-STD-005
- Owner: Chief Information Security Officer (CISO)
- Version: 5.1, effective 2026-05-01
- Related documents: API Security Guidelines, Incident Response Runbook, Data Retention and Deletion Policy

## 1. Purpose and scope

This standard sets the minimum authentication controls for customers who use online and mobile banking and
for the workforce (employees and contractors) who use internal systems of NexusAI Demo Bank. It covers
passwords, multi-factor authentication (MFA), login attempt limits, session timeouts, and privileged
access. Machine-to-machine authentication of API clients and API token lifetimes are defined in the API
Security Guidelines.

## 2. Passwords

- Workforce passwords must be at least 14 characters long; customer passwords must be at least 10
  characters long.
- Every new password is checked against a list of known breached passwords, both at creation and at every
  change.
- The last 12 passwords of an account cannot be reused.
- Passwords do not expire on a fixed schedule. A change is forced only when compromise is suspected.
- Passwords are stored only as salted hashes produced by a memory-hard algorithm (Argon2id).
- Password reset links are valid for 20 minutes and can be used only once.

## 3. Multi-factor authentication

- MFA is mandatory for every workforce account, for all remote access, and for every privileged action.
- Approved factors for the workforce are hardware security keys and authenticator app codes (TOTP). SMS
  one-time codes are prohibited for the workforce.
- Customers complete MFA at login from a new device, when adding a new payee, and before any change to
  their contact details. SMS one-time codes are accepted for customers only as a fallback factor.
- Workforce MFA enrollment must be completed before the first login to any internal system.

## 4. Login attempt limits and lockout

- Customer accounts are locked after 5 consecutive failed login attempts. The lock lasts 30 minutes and is
  lifted automatically, and each lockout is notified to the customer by email.
- Workforce accounts are locked after 10 consecutive failed login attempts and stay locked until the
  Service Desk unlocks them after verifying the user's identity by a call-back to a registered number.
- A login to a locked account returns error code AUTH-E-423 with a generic message that does not reveal
  whether the password was correct.
- When the Security Operations Center (SOC) sees more than 50 customer lockouts from one IP address range
  within one hour, it opens a credential-stuffing incident at SEV-3 under the Incident Response Runbook.

Failed attempts are counted per account and reset after a successful login. Login attempt limits apply to
interactive logins; request rate limits for APIs are set separately in the API Security Guidelines.

## 5. Session timeouts

- Customer online banking sessions expire after 5 minutes of inactivity and end after a maximum of 45
  minutes, after which the customer must log in again.
- The mobile banking app requires biometric or PIN re-authentication after 3 minutes in the background.
- Workforce sessions on internal applications are locked after 15 minutes of inactivity.
- Privileged sessions are terminated after 10 minutes of inactivity and after a maximum of 4 hours, and
  they are recorded for later review.

A session is invalidated on the server when it times out or when the user logs out; a client-side timer
alone is not sufficient.

## 6. Privileged access

Privileged accounts are separate from everyday accounts and are used only for administration. Privileged
rights are granted just in time through the access management tool after approval by the system owner, and
they expire automatically when the privileged session ends. Standing administrator rights are prohibited
outside approved break-glass accounts, whose use pages the SOC immediately.

Privileged access rights are reviewed every quarter by the system owner. Rights that are not confirmed in
the review are removed within 5 business days.

## 7. Logging and monitoring

Authentication events, including successful and failed logins, lockouts, MFA challenges, password changes,
and privileged session starts, are sent to the SOC in real time. These events are access logs under the
Data Retention and Deletion Policy. The SOC investigates impossible travel, logins from anonymizing
networks, and repeated MFA failures, and raises incidents under the Incident Response Runbook.

## 8. Exceptions

Exceptions to this standard require written approval by the CISO, documented compensating controls, and an
expiry date no more than 6 months after approval. Expired exceptions are reported to the Chief Risk Officer.
