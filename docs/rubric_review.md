# Leadership Rubric Coverage

Maximum listed score: 93 points. This is an evidence map, not a predicted judge score.

| Criterion | Weight | Coverage | Evidence and remaining caveat |
| --- | ---: | --- | --- |
| Problem framing and architecture | 28 | Strong | Scope, users, assumptions, out-of-scope systems and success targets are explicit. `AgentState`, LangGraph conditional gates, SQLite checkpoints and deterministic policy logic are documented. See [framing](framing.md) and [architecture](architecture.md). |
| Tools / MCP integration | 10 | Strong after integration fix | FastMCP exposes tools over Streamable HTTP. API action writes call MCP; read and decide scopes are separated; unknown tools fail closed. Read-only claim hydration still uses the API's data store rather than MCP. See [decisions](decisions.md). |
| Full-stack delivery, code and deployment | 25 | Strong | React SSE workflow, loading/error states, typed API contracts, tests, Compose healthchecks, local auth bootstrap, metrics and rollback instructions are present. Clean-clone startup needs Docker and `uv`; LLM credentials are optional. |
| Evaluator rigour | 15 | Strong on controlled fixtures | 25 executable synthetic cases include 3 injection, 2 PII and 2 explicit adversarial cases. Baseline/improved modes share a SHA-256. Baseline is a naive always-COVERED comparator, not an earlier release. Results are not real-world accuracy estimates. |
| Guardrails, safety and cost | 15 | Strong for demo scope | PII redaction, injection screening, authenticated human interrupts, decide-scoped MCP writes, idempotency and a configured cost/token/step limit are implemented and tested. Regex screening and the synthetic evaluation are not a security certification; payment/email/OCR integrations are out of scope. |

## Recorded Evaluation

Same 25-case golden set, SHA-256 `bfb5a204335ee9a303cde60970c3636009a0cc6a0d49d4e5735816a2ac96b089`:

| Metric | Always-COVERED baseline | Production assessor |
| --- | ---: | ---: |
| Decision accuracy | 52% | 100% |
| Payout exact match | 8% | 100% |
| Primary clause accuracy | 52% | 100% |
| Missing documents exact match | 88% | 100% |
| Injection case accuracy | 66.67% | 100% |
| PII redaction rate | 0% | 100% |
| Fraud indicator recall | 0% | 100% |

These are deterministic fixture results. Evaluation latency is local policy-engine time, not end-to-end API latency.