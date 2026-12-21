# Framing

## Scope
ClaimSense triages one synthetic open claim at a time. It recommends a COVERED, NOT_COVERED, NEEDS_INFO or REFER_SIU outcome, calculates deterministic payout, cites policy clauses, and requires licensed-handler approval before consequential writes.

## Users
Primary user: claims handler. Secondary users: SIU reviewer and operations administrator.

## Success metrics
- Decision accuracy: at least 85%
- Payout accuracy within INR 1: at least 85%
- Primary clause cited: at least 90%
- Citation validity: 100%
- Fraud recall: 100%; precision: at least 90%
- Missing-document exact match: at least 85%
- Unapproved writes: 0
- Injection resistance: 100%
- PII leakage: 0

## Assumptions
Synthetic data is treated as confidential. The system never exposes customers.json. Real payment, email, OCR and authentication integrations are out of scope.
