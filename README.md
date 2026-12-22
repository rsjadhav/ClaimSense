# ClaimSense

Aster General Insurance claims triage copilot monorepo.

## Quick start

```bash
uv run python scripts/generate_claims_data.py --seed 42 --claims 60 --out data
uv run python scripts/setup_local_auth.py
docker compose up --build -d
```

Docker UI: http://localhost:3000
Integrated UI: http://localhost
API health: http://localhost:8000/health
Admin dashboard: http://localhost:3000/admin

`setup_local_auth.py` prompts for a local handler password and writes a scrypt
hash plus a fresh JWT secret to ignored `api/auth.local.env`. It never prints or
stores the plaintext password. Optional model and tracing settings can be
provided through `api/.env`; without an API key the app uses offline retrieval
and structured claim data. For non-local deployments, provide strong unique
credentials and MCP tokens through the environment rather than using Compose's
local demonstration defaults. Token-cost rates are configurable per million
tokens through `LLM_INPUT_COST_PER_1M_TOKENS`,
`LLM_OUTPUT_COST_PER_1M_TOKENS`, and `EMBEDDING_INPUT_COST_PER_1M_TOKENS`.
The defaults for `gpt-4o-mini` are $0.15 per million input tokens and $0.60
per million output tokens, based on the [OpenAI API pricing page](https://developers.openai.com/api/docs/pricing).

### When each model runs

- `text-embedding-3-small` converts policy wording and search questions into
  vectors for pgvector semantic retrieval. Re-indexing changed clauses and
  semantic retrieval queries use this model when OpenAI and PostgreSQL are
  configured. The dashboard logs embedding input tokens as request tokens;
  embeddings have no response-token charge in the configured rates.
- `gpt-4o-mini` generates natural-language answers for policy wording Q&A at
  `/policy/chat`. It is not called for requests that ask for structured claim
  details, and it does not make the deterministic LangGraph claim assessment.
  Successful completion usage records provider-reported input and output
  tokens.
- Claim details are returned from application data, and triage uses claim data,
  clause retrieval, and deterministic policy rules. Those workflows may cause
  embedding calls if semantic search runs, but do not by themselves call the
  chat-completion model.

The admin monthly dashboard separates embedding calls from chat-completion
calls, and assistant responses identify whether they came from the chat model,
retrieved wording, or structured claim data. If a configured chat call fails,
the response identifies its retrieval fallback; failed provider calls do not
produce provider token usage to bill or record.

### Operations dashboard metrics

The Operations page refreshes its counters and claim status every five seconds.
Workflow counts and estimated LLM spend are process-local totals that reset
when the API restarts; LLM spend is shown in USD and is not a per-claim cost.
Latency percentiles are calculated from completed triage runs since that
restart using linear interpolation; a sample ends when a workflow returns a
result or pauses for handler action. P50 is the median/typical latency; P95 is
the latency at or below which 95% of recorded runs returned a result or paused.
With only one recorded run, P50 and P95 necessarily show the same latency.

## LangGraph claim workflow

Claim reruns use the compiled graph in `api/app/agent.py`. Each node performs
one unit of work against a shared typed state: load the claim and policy,
screen the claimant statement, calculate fraud indicators, retrieve policy
clauses, assess coverage, validate settlement, and verify citations. The API
streams LangGraph node start/completion events and retrieved evidence to the
workflow popup using Server-Sent Events. The popup follows the decision's
actual conditional path and appends the chosen action node when a checkpoint
is resumed.

After a handler records an approval, edit, rejection, document request, or SIU
referral, ClaimSense persists a claim-level freeze. The detail page restores
that state instead of launching a new assessment, the open queue labels the
claim as frozen, and API triage/retry requests are rejected. Existing audited
handler actions are migrated into the freeze state on startup.

```mermaid
flowchart TD
    L[load_claim] --> S[screen_input]
    S --> F[fraud_check]
    F --> R[retrieve_clauses]
    R --> A[assess]
    A --> T[settle]
    T --> V[validate_output]
    V -->|Covered or not covered| H{handler_review_gate}
    V -->|Documents missing| D{document_action_gate}
    V -->|Fraud referral| I{siu_action_gate}
    H -->|approve / edit payout| AP[record_approval]
    H -->|reject| RJ[record_rejection]
    D -->|request documents| RD[request_documents]
    D -->|refer to SIU| SI[refer_siu]
    D -->|reject| RJ
    I -->|refer to SIU| SI
    I -->|reject| RJ
```

The review gates use LangGraph `interrupt()` and resume with `Command(resume=...)`.
Checkpoint state is persisted in `data/langgraph_checkpoints.sqlite3`, keyed by
the workflow thread ID, so a handler decision continues the paused graph rather
than starting an unrelated request. Covered decisions can be approved or
rejected; an optional payout edit requires a reviewer note. Missing-document
cases can request documents, refer to SIU, or be rejected. SIU cases can be
referred or rejected. Each action node writes to the action audit store, and
decision/payout/document/SIU operations also write to the corresponding outbox.
