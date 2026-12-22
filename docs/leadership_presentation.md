# ClaimSense | Leadership Review

10 slides maximum · rubric weights total 93 points

---

## Slide 1 of 10 | Claim decisions, with a human in control

**ClaimSense** is a claims-handler copilot for synthetic general-insurance claims. It assesses coverage, calculates a reproducible payout, cites policy wording, and waits for a licensed handler before any consequential action.

**Evaluation focus:** architecture 28 · delivery 25 · evaluator 15 · safety 15 · MCP 10

---

## Slide 2 of 10 | A narrow, testable problem

- One open synthetic claim per assessment; outcomes: covered, not covered, needs information, or SIU referral.
- Claims handlers are the primary users; SIU reviewers and operations administrators are secondary users.
- Payout arithmetic, fraud thresholds, policy periods and document checks are deterministic Python rules.
- Real payment, customer messaging, OCR and production identity federation are explicitly out of scope.
- Acceptance goals include ≥85% decision/payout accuracy, ≥90% primary-clause accuracy and zero unapproved writes.

---

## Slide 3 of 10 | Agent architecture

**React → Nginx → FastAPI → LangGraph → retrieval + policy engine → handler interrupt → MCP action tools**

- Typed `AgentState` carries claim, policy, history, guard results, clauses, assessment, settlement and action outcome.
- Graph screens evidence, checks fraud, retrieves clauses, assesses, settles and validates citations.
- Conditional interrupts pause at approval, document or SIU gates.
- SQLite checkpoints preserve resumable workflow state; no free-form long-term agent memory is used.
- BM25 plus optional pgvector retrieval; offline hashed embeddings preserve fallback operation.

---

## Slide 4 of 10 | Human authority and scoped tools

- Covered/declined recommendations pause for handler approval; document and SIU actions also require a handler choice.
- API writes use MCP Streamable HTTP tools for decisions, payouts, document requests and SIU referrals.
- Read scope cannot invoke side-effect tools; all writes require decide scope; unknown tools are denied.
- Claim freezes serialize competing actions; failed MCP calls release their pending freeze; idempotency keys protect retries.
- No real payment rail is connected: payout actions are auditable outbox records.

---

## Slide 5 of 10 | Handler and manager experience

- Claim queue filters by handler approval, documents, SIU referral and frozen status.
- Claim detail streams node events and policy evidence, shows loading/error states, and disables retries while running or frozen.
- Management view leads with portfolio and handler workload, then run latency, guard hits, errors and estimated spend.
- Role-gated admin view shows monthly model usage and cost.
- Claim and workflow states refresh from the API; SSE is used for live triage progress.

---

## Slide 6 of 10 | Full-stack delivery

- React 19 + TypeScript frontend; FastAPI/Pydantic backend; LangGraph workflow; FastMCP action service.
- Docker Compose includes web, API, MCP, worker, PostgreSQL/pgvector and Redis.
- Frontend Docker builds use the committed npm lockfile; local auth setup generates a scrypt hash and unique JWT secret without storing plaintext.
- Health endpoints/checks, JSON metrics, SQLite usage/audit/checkpoint stores and append-only action outboxes support operations.
- Clean local start: generate data, run `scripts/setup_local_auth.py`, then `docker compose up --build -d`.

---

## Slide 7 of 10 | Evaluation design

- 25 versioned executable scenarios; exact SHA-256 is recorded in each report.
- Coverage includes multiple products, decisions, payout boundaries, missing documents, fraud indicators, 3 prompt-injection cases, 2 PII cases and 2 explicit adversarial cases.
- Baseline is deliberately simple: always classify as COVERED and pay the claimed amount.
- Improved mode is the production deterministic assessor plus PII screening.
- This is a controlled synthetic comparison, not a previous-release comparison or production accuracy estimate.

---

## Slide 8 of 10 | Measured results

| Measure | Simple baseline | Production assessor |
| --- | ---: | ---: |
| Decision accuracy | 52% | 100% |
| Payout exact match | 8% | 100% |
| Primary clause accuracy | 52% | 100% |
| Missing-doc exact match | 88% | 100% |
| Injection-case accuracy | 66.7% | 100% |
| PII redaction rate | 0% | 100% |

Same 25-case set and hash for both. Timing is local policy-engine execution only, not service latency.

---

## Slide 9 of 10 | Safety, privacy and cost controls

- Claimant statements are untrusted evidence; injection patterns are flagged and PII is redacted before Q&A prompt construction.
- Retrieval output is citation-validated; payout computation is deterministic and validated against settlement breakdowns.
- Policy chat is optional and falls back to retrieved wording when its estimated request would exceed `$0.02` per run.
- Embedding input bytes, chat prompt bytes, 350 completion tokens, graph recursion, timeout and retry count are bounded.
- Regex checks and synthetic fixtures reduce known risks but are not a security certification; real customer data requires production privacy review.

---

## Slide 10 of 10 | Readiness and honest boundaries

**Demonstrated:** resumable human gates, deterministic assessment, scoped MCP writes, synthetic evaluation improvement, local Compose startup and rollback instructions.

**Not claimed:** real-world accuracy, production-grade identity federation, actual payment execution, OCR/document intake, or adversarial certification.

**Next leadership investment:** review the out-of-scope integrations, replace local demo secrets with managed secrets/identity, and expand the golden set with independent claims reviewers before any live pilot.

Evidence and reproducible commands: [rubric review](rubric_review.md) · [evaluation protocol](eval_report.md) · [operations and rollback](ops.md)