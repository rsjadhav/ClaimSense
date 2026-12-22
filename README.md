# ClaimSense

Aster General Insurance claims triage copilot monorepo.

## Quick start

```bash
python scripts/generate_claims_data.py --seed 42 --claims 60 --out data
docker compose up --build
```

API: http://localhost/api/health
UI: http://localhost
Admin dashboard: http://localhost/admin

The local API container loads ignored credentials from `api/auth.local.env`; set
`AUTH_USERNAME`, `AUTH_PASSWORD_HASH` (`scrypt:salt:hash` format), and a unique
`JWT_SECRET_KEY` there for other environments. Token-cost rates are configurable
per million tokens through `LLM_INPUT_COST_PER_1M_TOKENS`,
`LLM_OUTPUT_COST_PER_1M_TOKENS`, and `EMBEDDING_INPUT_COST_PER_1M_TOKENS`.
The defaults for `gpt-4o-mini` are $0.15 per million input tokens and $0.60
per million output tokens, based on the [OpenAI API pricing page](https://developers.openai.com/api/docs/pricing).
