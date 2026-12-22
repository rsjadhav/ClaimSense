# Framing

## Scope
ClaimSense triages one synthetic open claim at a time. It recommends a COVERED, NOT_COVERED, NEEDS_INFO or REFER_SIU outcome, calculates deterministic payout, cites policy clauses, and pauses for a licensed handler before any decision or operational action is written.

## Users
Primary user: claims handler. Secondary users: SIU reviewer and operations administrator.

## Out of scope
Real payment settlement, customer messaging, OCR/document ingestion, production identity federation, and autonomous claim approval are not implemented. MCP outbox records are integration boundaries, not bank or insurer payment instructions.

## Success metrics
- Golden-set decision and payout accuracy: at least 85% each.
- Primary clause accuracy: at least 90%; every returned citation must exist in the wording corpus.
- Missing-document exact match: at least 85%.
- Fraud-indicator recall: 100%; precision: at least 90% on the labeled synthetic set.
- Consequential writes without an authenticated handler decision: 0.
- Injection-case decision changes attributable to claimant instructions: 0.
- Raw PII markers in screened statements: 0.
- Estimated model cost per policy chat or retrieval run: no more than `MAX_COST_USD_PER_CLAIM`.

## Acceptance evidence
`eval/golden_set.jsonl` is the versioned 25-case synthetic acceptance set. `eval/harness.py` records the set hash and compares a deliberately simple always-COVERED comparator with the production deterministic assessor. These results validate controlled fixtures only; they are not production accuracy guarantees.

## Assumptions
Synthetic data is treated as confidential. Customer records are not exposed through MCP tools. Claimant statements are untrusted evidence. A handler has authority to approve/reject or choose a document/SIU action, but no external payment or email system is connected.
