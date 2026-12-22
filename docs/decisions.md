# Decisions

- DATA_DIR is configurable and no runtime path reads ground_truth.jsonl.
- The policy engine owns all deterministic fraud, period, document and payout calculations.
- Claimant text is evidence only and is screened for PII and injection before model use.
- COVERED and NOT_COVERED require human approval; NEEDS_INFO and REFER_SIU use write tools without payout.
- MCP reads use the read token; every MCP side-effect tool, including document requests and SIU referrals, requires the decide token. Unknown tool names are denied.
- API actions reserve the claim freeze before MCP invocation to serialize concurrent decisions, then release that reservation if MCP fails. MCP outbox keys are idempotent for retries.
- Approval writes are idempotent by thread and claim key.
- Model calls are optional. Query/prompt bytes, completion tokens, estimated spend, graph recursion, timeout and retry count are bounded. Budget exhaustion returns retrieved wording rather than calling the chat model.
