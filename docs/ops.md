# Operations and Rollback

## Startup
From a clean clone, generate the deterministic sample data and local credentials, then start the stack:

```powershell
uv run python scripts/generate_claims_data.py --seed 42 --claims 60 --out data
uv run python scripts/setup_local_auth.py
docker compose up --build -d
```

`api/.env` is optional for local startup. `api/auth.local.env` is ignored and generated locally. Without an LLM key, retrieval uses the offline embedding fallback and policy chat returns retrieved wording. Docker UI is `http://localhost:3000`; integrated Nginx UI is `http://localhost`.

## Observability
Compose healthchecks monitor the API and frontend processes; Redis and PostgreSQL have service healthchecks. `GET /health` reports MCP, Redis, PostgreSQL, data and LLM-key availability. `GET /metrics` reports run/error/guard counters, latency percentiles, token/cost totals, rate-limit waits and retries. These API counters are process-local; monthly token usage is persisted separately in SQLite.

## Rollback
Record the last known-good Git commit before release. To roll back, check out that commit in a clean worktree and run `docker compose up --build -d`; verify `docker compose ps` and `http://localhost:8000/health`. Keep the persistent PostgreSQL volume, SQLite audit/checkpoint files and append-only outbox JSONL records. Do not run `docker compose down -v` during rollback. After validation, return to the release branch/commit and rebuild.

## Cost and scope
`MAX_COST_USD_PER_CLAIM` bounds the conservative policy-chat estimate and embedding input bytes; chat completions are capped at 350 output tokens. Claim triage is deterministic and does not call the chat-completion model. The cap and usage dashboard are estimates/configuration controls, not a provider billing guarantee; verify rates when changing model/provider.
