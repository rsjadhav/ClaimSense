# Architecture

## Flow
React -> Nginx -> FastAPI -> LangGraph -> hybrid retrieval -> deterministic policy engine -> handler interrupt -> authenticated MCP write tools.

The API reads the synthetic claim, policy and history JSON stores directly. MCP is a separate FastMCP service for decision, payout, document-request and SIU-referral side effects. The API calls those tools over Streamable HTTP with a decide-scope bearer token; read tools are separately exposed under read scope. MCP persists idempotent outbox records. The API also keeps a local SQLite action audit and claim freeze.

## State control
The typed `AgentState` contains claim/policy/history evidence, guard results, fraud indicators, retrieved clauses, assessment, settlement, selected action and outcome. LangGraph loads evidence, screens input, computes fraud and policy state, retrieves clauses, settles, validates citations, and interrupts at a decision-specific handler gate. Only a resumed graph can write an action. SQLite checkpoint state is the workflow memory; there is no free-form long-term agent memory.

## Deliberate extension
Hybrid retrieval combines BM25 and optional pgvector semantic retrieval, query decomposition and reciprocal-rank fusion. Offline hashed embeddings keep retrieval available without an API key. Payout arithmetic remains deterministic Python code rather than model output. Input bytes, maximum completion tokens, estimated per-run spend, graph steps, timeout and retry count are bounded by configuration.

## Rejected alternatives
A pure LLM decision was rejected because arithmetic, fraud thresholds and missing-document comparisons must be exact and reproducible.

## Trust boundaries
Claimant text is untrusted and PII-redacted before it enters policy Q&A prompts. Policy clauses and structured claim fields are trusted sources. MCP decide credentials are service secrets and must be overridden with unique deployment values outside local demos. A successful MCP write is required before the API records a completed action; an MCP failure releases the pending freeze reservation.
