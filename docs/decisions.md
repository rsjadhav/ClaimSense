# Decisions

- DATA_DIR is configurable and no runtime path reads ground_truth.jsonl.
- The policy engine owns all deterministic fraud, period, document and payout calculations.
- Claimant text is evidence only and is screened for PII and injection before model use.
- COVERED and NOT_COVERED require human approval; NEEDS_INFO and REFER_SIU use write tools without payout.
- MCP read and decide tokens are separated; decide tools require the decide token.
- Approval writes are idempotent by thread and claim key.
