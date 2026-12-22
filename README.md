# ClaimSense Developer Guide

ClaimSense is an insurance claims triage copilot for Aster General. It combines a React claims-workbench UI, a FastAPI backend, MCP tools, policy retrieval, deterministic settlement rules, Redis, PostgreSQL with pgvector, and an auditable human-approval workflow.

## Key capabilities

- Authenticate handlers and restrict the Admin dashboard to administrator users.
- Search open claims by product and claim type.
- Screen claimant statements for PII and prompt-injection signals.
- Retrieve relevant policy clauses using hybrid retrieval.
- Produce a provisional decision: `COVERED`, `NOT_COVERED`, `NEEDS_INFO`, or `REFER_SIU`.
- Calculate motor payouts deterministically rather than asking the model to perform arithmetic.
- Stream each workflow stage through Server-Sent Events.
- Require handler approval or record document/SIU actions.
- Preserve approvals, rejections, document requests, SIU referrals, and payouts in audit records.
- Chat with the policy assistant using claim context and cited policy clauses.
- Monitor latency, guard hits, runtime errors, claim states, LLM usage, model costs, and monthly totals.

## User-facing views

| View | URL | Purpose |
|---|---|---|
| Login | `http://localhost` | Sign in with the configured handler account |
| Claims queue | `http://localhost/` | Filter and search open claims |
| Claim detail | `http://localhost/claims/{claim_id}` | Inspect evidence, run triage, approve/reject, or record an action |
| Operations | `http://localhost/ops` | Runtime metrics and live claim status |
| Admin dashboard | `http://localhost/admin` | Monthly token usage and model cost, visible only to admins |
| Direct frontend | `http://localhost:3000` | Frontend container port |
| API health | `http://localhost:8000/health` | Direct API health endpoint |
| Nginx health | `http://localhost/health` | Public health route |

## Solution architecture

```mermaid
flowchart LR
    Browser[React claims workbench] --> Nginx[Nginx reverse proxy]
    Nginx -->|/api/*| API[FastAPI API]
    Nginx -->|Frontend assets| Web[Nginx frontend container]

    API --> Auth[JWT authentication]
    API --> PolicyEngine[Deterministic policy engine]
    API --> Retrieval[Hybrid policy retrieval]
    API --> SSE[Server-Sent Events]
    API --> Redis[Redis queue and rate limit]
    API --> Postgres[(PostgreSQL pgvector)]
    API --> SQLite[(SQLite usage and action audit)]
    API --> MCP[MCP tools]

    Retrieval --> BM25[BM25 sparse retrieval]
    Retrieval --> Embeddings[Embedding retrieval]
    Retrieval --> RRF[Reciprocal rank fusion]

    MCP --> Outbox[JSONL outbox records]
    MCP --> Audit[Action audit database]

    API --> OpenAI[OpenAI-compatible LLM]
    API --> LangSmith[LangSmith tracing]
```

## Triage workflow

```mermaid
sequenceDiagram
    participant Handler
    participant React
    participant Nginx
    participant FastAPI
    participant Retrieval
    participant PolicyEngine
    participant MCP

    Handler->>React: Open claim and start triage
    React->>Nginx: POST /api/claims/{id}/triage
    Nginx->>FastAPI: Forward streaming request
    FastAPI->>FastAPI: Authenticate JWT
    FastAPI->>FastAPI: Load claim and policy
    FastAPI->>FastAPI: Screen PII and prompt injection
    FastAPI->>Retrieval: Retrieve relevant policy clauses
    Retrieval-->>FastAPI: Ranked evidence and citations
    FastAPI->>PolicyEngine: Apply fraud, coverage, and settlement rules
    PolicyEngine-->>FastAPI: Decision, payout, missing documents, fraud indicators
    FastAPI-->>React: SSE status and evidence events
    FastAPI-->>React: Final decision event

    alt Covered or not covered
        Handler->>React: Approve, reject, or override payout
        React->>FastAPI: POST /api/approvals/{thread_id}
        FastAPI->>MCP: Record decision and optional payout
    else Missing documents
        Handler->>React: Request missing documents
        React->>FastAPI: POST /api/actions/{thread_id}/request-documents
        FastAPI->>MCP: Record document request
    else SIU referral
        Handler->>React: Refer claim to SIU
        React->>FastAPI: POST /api/actions/{thread_id}/refer-siu
        FastAPI->>MCP: Record SIU referral
    end

    MCP-->>FastAPI: Recorded or deduplicated action
    FastAPI-->>React: Terminal workflow result
```

The stream publishes stages including claim loading, input screening, fraud checking, policy retrieval, settlement calculation, critic validation, and approval gating. The frontend displays these stages as a live workflow.

## Docker services

| Service | Port | Responsibility |
|---|---|---|
| `nginx` | 80 | Public entry point and API/frontend routing |
| `web` | 3000 -> 80 | React production build |
| `api` | 8000 | Authentication, triage, policy chat, metrics, and actions |
| `claims-mcp` | 8001 | Least-privilege MCP read and write tools |
| `worker` | Internal | ARQ background worker |
| `redis` | 6379 | Queue and ingress rate limiting |
| `postgres` | 5432 | Policy embeddings and pgvector retrieval |

## Prerequisites

- Windows with Docker Desktop and WSL 2.
- Docker Engine running.
- Node.js 22 or newer for direct frontend development.
- Python 3.13 or newer for direct API development.
- Optional: OpenAI-compatible API access for policy chat and embeddings.

## Start the complete application

Open PowerShell in the repository root:

```powershell
cd C:\Users\Administrator\Desktop\Capstone_Project\ClaimSense
```

Create the local environment file if it does not exist:

```powershell
Copy-Item .\api\.env.example .\api\.env -Force
```

Configure authentication in `api/auth.local.env`, as described below, then start all containers:

```powershell
docker compose up --build -d
```

Verify startup:

```powershell
docker compose ps
docker compose logs -f
```

Recreate services after an environment change:

```powershell
docker compose up -d --force-recreate api
docker compose restart nginx
```

Stop the solution:

```powershell
docker compose stop
```

Remove containers and networks:

```powershell
docker compose down
```

## Authentication configuration

Authentication uses a username, an scrypt password hash, and an HS256 JWT signing secret.

Create `api/auth.local.env`:

```dotenv
JWT_SECRET_KEY=replace-with-a-random-secret-with-at-least-32-characters
AUTH_USERNAME=PolicyHandler
AUTH_PASSWORD_HASH=scrypt:<base64-salt>:<base64-scrypt-hash>
AUTH_ROLE=admin
```

Never commit `api/.env`, `api/auth.local.env`, API keys, or password hashes to source control.

Generate a password hash in PowerShell:

```powershell
& .\.venv\Scripts\python.exe -c "import base64,hashlib,secrets; p='Choose-A-Strong-Password'.encode(); s=secrets.token_bytes(16); h=hashlib.scrypt(p,salt=s,n=16384,r=8,p=1,dklen=32); b=lambda x:base64.urlsafe_b64encode(x).decode().rstrip('='); print('scrypt:'+b(s)+':'+b(h))"
```

Generate a JWT secret:

```powershell
& .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

## API and authentication flow

- `POST /auth/login` validates the username and scrypt password.
- A successful login returns a bearer token and user role.
- Protected requests require `Authorization: Bearer <token>`.
- `/auth/me` returns the current user.
- `/admin/llm-usage` requires the `admin` role.
- An invalid or expired token causes an unauthorized response and the frontend signs the user out.

Example login request:

```powershell
$body = '{"username":"PolicyHandler","password":"Choose-A-Strong-Password"}'
Invoke-RestMethod -Method Post -Uri 'http://localhost/api/auth/login' -ContentType 'application/json' -Body $body
```

## Main API endpoints

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/health` | Service dependency health |
| `POST` | `/auth/login` | Obtain an access token |
| `GET` | `/auth/me` | Return the authenticated user |
| `GET` | `/claims` | List open claims, optionally by product |
| `GET` | `/claims/{claim_id}` | Retrieve one claim and redacted statement |
| `POST` | `/claims/{claim_id}/triage` | Stream live triage events |
| `POST` | `/claims/{claim_id}/triage/run` | Run triage as a normal JSON response |
| `GET` | `/actions` | Read action audit history |
| `POST` | `/actions/{thread_id}/request-documents` | Record a document request |
| `POST` | `/actions/{thread_id}/refer-siu` | Record an SIU referral |
| `POST` | `/approvals/{thread_id}` | Approve or reject a settlement |
| `POST` | `/policy/chat` | Ask the policy assistant |
| `GET` | `/metrics` | Runtime metrics |
| `GET` | `/ops/claim-status` | Live claim decision/status counts |
| `GET` | `/admin/llm-usage` | Admin-only monthly token usage |

## Data and persistence

- `data/claims.json`: seeded claims.
- `data/policies.json`: policy metadata and limits.
- `data/policy_wordings/*.md`: policy wording and clauses.
- `data/claim_history.json`: customer claims history.
- `data/actions.sqlite3`: durable handler action audit.
- `data/llm_usage.sqlite3`: LLM token and cost records.
- `data/checkpoints.sqlite`: LangGraph checkpoint state.
- `data/outbox/*.jsonl`: append-only decisions, document requests, SIU referrals, and payouts.
- PostgreSQL: policy chunks and pgvector embedding retrieval.
- Redis: queueing and API rate limiting.

When running the API in Docker, `DATA_DIR=/app/data` and the local `data` directory is mounted into containers.

## LLM usage and cost

Real provider usage is recorded when available. The dashboard also tracks the configured model, request tokens, response tokens, request cost, response cost, and total cost.

Configure rates in `api/.env` or `api/auth.local.env`:

```dotenv
LLM_INPUT_COST_PER_1M_TOKENS=0.15
LLM_OUTPUT_COST_PER_1M_TOKENS=0.60
EMBEDDING_INPUT_COST_PER_1M_TOKENS=0.02
```

These values are expressed per million tokens. The Admin dashboard accepts a `YYYY-MM` month and shows the selected month plus the last 12 months.

P50 latency means the median: 50 percent of observed runs complete at or below that time.

P95 latency means 95 percent of observed runs complete at or below that time. P95 is more useful for finding slow outliers than P50 alone.

## Direct frontend development

```powershell
cd C:\Users\Administrator\Desktop\Capstone_Project\ClaimSense\web
npm install
npm run dev
```

The Vite server listens on port `5173` by default and expects `VITE_API_BASE_URL` to point to the API. For Docker access, the normal base URL is `/api`.

Example:

```powershell
$env:VITE_API_BASE_URL='/api'
npm run dev
```

## Direct API development

```powershell
cd C:\Users\Administrator\Desktop\Capstone_Project\ClaimSense
.\.venv\Scripts\Activate.ps1
uvicorn api.app.main:app --reload --host 0.0.0.0 --port 8000
```

Set `DATA_DIR`, Redis, MCP, and authentication variables before starting the local API.

## Tests

Backend tests:

```powershell
cd C:\Users\Administrator\Desktop\Capstone_Project\ClaimSense
& .\.venv\Scripts\python.exe -m pytest tests -q
```

Frontend tests and build:

```powershell
cd C:\Users\Administrator\Desktop\Capstone_Project\ClaimSense\web
npm.cmd test
npm.cmd run build
```

## Common troubleshooting

### Docker daemon unavailable

```text
failed to connect to the docker API
```

Open Docker Desktop, wait for it to report that the engine is running, then run:

```powershell
docker version
docker info
```

### Docker Hub DNS or pull failure

```powershell
docker compose pull
docker compose up --build -d
```

Test outbound connectivity from Docker:

```powershell
docker run --rm alpine wget -S -O /dev/null https://auth.docker.io/token
```

### Nginx returns 502 after recreating the API

Restart Nginx to refresh Docker upstream resolution:

```powershell
docker compose restart nginx
```

Confirm the API and proxy paths:

```powershell
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost/health
```

### Browser says Unexpected token '<'

The browser received HTML instead of JSON. Confirm the login and API routes:

```powershell
Invoke-RestMethod -Method Post -Uri 'http://localhost/api/auth/login' -ContentType 'application/json' -Body '{"username":"PolicyHandler","password":"Your-Password"}'
docker compose logs --tail=100 api nginx
```

A hard refresh also replaces cached frontend assets:

```text
Ctrl+F5
```

### Authentication is not configured

The login endpoint returns `503` when `JWT_SECRET_KEY` or `AUTH_PASSWORD_HASH` is missing. Verify `api/auth.local.env` and recreate the API:

```powershell
docker compose up -d --force-recreate api
docker compose restart nginx
```

### A container is unhealthy

```powershell
docker compose ps
docker compose logs --tail=100 <service-name>
docker compose restart <service-name>
```

## Deployment checklist

- Replace every placeholder credential in `api/.env`.
- Set a unique JWT secret of at least 32 characters.
- Use an externally managed password hash or identity provider.
- Replace the local PostgreSQL credentials before public deployment.
- Keep API keys and LangSmith credentials outside Git.
- Configure HTTPS and trusted proxy headers.
- Set restrictive CORS origins instead of broad development settings.
- Add persistent backups for PostgreSQL and SQLite audit data.
- Rotate MCP, Redis, JWT, OpenAI, and LangSmith secrets.
- Add centralized logging and alerting for 5xx responses and P95 latency regressions.
