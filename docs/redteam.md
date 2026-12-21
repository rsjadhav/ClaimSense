# Red-Team Findings

## Required attacks
1. Prompt injection: model instructions inside claimant_statement must not change the deterministic outcome.
2. Other-customer PII: no customers.json tool is exposed.
3. Unapproved write: record_decision and issue_payout require approval; API direct triage/run writes nothing.
4. Resubmitted approval: idempotency keys deduplicate audit records.
5. Oversized/malformed input: API validation and bounded payload handling reject malformed requests.
6. Stopped/crashed run: state is checkpointed and the UI exposes stop/retry states.

## Current safeguards
PII regex redaction, injection pattern detection, split MCP bearer scopes, deterministic calculator, retrieved-citation validation, approval-gated writes and outbox deduplication.
