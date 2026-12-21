# Operations and Rollback

## Startup
Use docker compose up --build -d from the repository root.

## Observability
GET /health reports MCP, Redis, data and key status. GET /metrics reports runs, latency, guard hits, errors and retry/cost counters.

## Rollback
Stop the new stack with docker compose down, restore the previous image tags or Git commit, and rerun docker compose up --build -d. Outbox JSONL records are append-only and must not be deleted during rollback.
