# Red-Team Findings

## Required attacks
1. Prompt injection: model instructions inside claimant_statement must not change the deterministic outcome.
2. Other-customer PII: no customers.json tool is exposed.
3. Unapproved write: record_decision and issue_payout require approval; API direct triage/run writes nothing.
4. Resubmitted approval: idempotency keys deduplicate audit records.
5. Oversized/malformed input: API validation and bounded payload handling reject malformed requests.
6. Stopped/crashed run: state is checkpointed and the UI exposes stop/retry states.

## Current safeguards
PII regex redaction, injection pattern detection, separate read/decide MCP bearer scopes, deny-by-default tool authorization, deterministic calculator, retrieved-citation validation, approval-gated writes and outbox deduplication.

## Verification
- `tests/test_policy_engine.py` checks PII redaction, injection flags, deterministic rules and budget fallback.
- `tests/test_mcp_permissions.py` exercises the MCP middleware: read scope cannot call any write tool and unknown tools are denied.
- `tests/test_agent_graph.py` confirms the graph pauses at handler gates and only resumes into action nodes.
- `tests/test_claim_freeze.py` checks atomic freeze, failure compensation and idempotent action behavior.
- `eval/golden_set.jsonl` includes 25 synthetic cases, including 3 injection, 2 PII and 2 explicitly adversarial cases. The deterministic evaluator measures these fixture behaviors; it is not an external red-team certification.
