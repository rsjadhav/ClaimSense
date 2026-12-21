# Architecture

## Flow
React -> Nginx -> FastAPI -> LangGraph -> hybrid retrieval -> deterministic policy engine -> MCP write tools.

Redis provides queue and streaming infrastructure. MCP is separate and exposes least-privilege read and decide tools. SQLite provides durable LangGraph checkpoints.

## State control
The graph loads evidence, screens input, computes fraud and policy state, retrieves clauses, assesses, settles, validates, interrupts for approval, and only then acts.

## Deliberate extension
Hybrid retrieval combines BM25 and offline character/term dense fallback, query decomposition and reciprocal-rank fusion. Payout arithmetic remains deterministic Python code rather than model output.

## Rejected alternatives
A pure LLM decision was rejected because arithmetic, fraud thresholds and missing-document comparisons must be exact and reproducible.
