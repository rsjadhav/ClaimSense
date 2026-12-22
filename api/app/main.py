from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite
import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from langsmith import traceable
from openai import AsyncOpenAI

try:
    import redis.asyncio as redis_async
except ImportError:
    redis_async = None

from .auth import create_access_token, decode_access_token, verify_password
from .contracts import (
    ApprovalIn,
    ClaimAssistantDetails,
    ClaimDetail,
    ClaimSummary,
    LoginIn,
    LoginOut,
    PayoutBreakdown,
    PolicyChatIn,
    PolicyChatOut,
    TriageResult,
)
from .policy_engine import assess_claim, screen_claimant_statement
from .policy_store import PostgresPolicyStore
from .prompts.registry import PromptRegistry
from .retrieval import ClauseIndex

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
MCP_URL = os.getenv("MCP_URL", "http://localhost:8001/mcp")
MCP_READ_TOKEN = os.getenv("MCP_READ_TOKEN", "cs_read_scoped_token_2026")
MCP_DECIDE_TOKEN = os.getenv("MCP_DECIDE_TOKEN", "cs_decide_scoped_token_2026")
DATABASE_URL = os.getenv("DATABASE_URL", "")
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "PolicyHandler")
AUTH_PASSWORD_HASH = os.getenv("AUTH_PASSWORD_HASH", "")
AUTH_ROLE = os.getenv("AUTH_ROLE", "admin")
LLM_INPUT_COST_PER_1M_TOKENS = float(os.getenv("LLM_INPUT_COST_PER_1M_TOKENS", "0.15"))
LLM_OUTPUT_COST_PER_1M_TOKENS = float(os.getenv("LLM_OUTPUT_COST_PER_1M_TOKENS", "0.60"))
EMBEDDING_INPUT_COST_PER_1M_TOKENS = float(os.getenv("EMBEDDING_INPUT_COST_PER_1M_TOKENS", "0.02"))
logger = logging.getLogger(__name__)

app = FastAPI(title="ClaimSense Triage Copilot", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
index = ClauseIndex(DATA_DIR)
prompt_registry = PromptRegistry()
policy_store: PostgresPolicyStore | None = None
chat_client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")) if os.getenv("OPENAI_API_KEY") else None
_metrics = {"runs":0,"errors":0,"guard_hits":0,"tokens":0,"cost_usd":0.0,"latencies":[],"rate_limit_waits":0,"retries":0}
ACTION_DB = DATA_DIR / "actions.sqlite3"
USAGE_DB = DATA_DIR / "llm_usage.sqlite3"


@app.middleware("http")
async def require_jwt(request: Request, call_next):
    if request.method == "OPTIONS" or request.url.path in {"/health", "/auth/login"}:
        return await call_next(request)
    if len(JWT_SECRET_KEY) < 32:
        return JSONResponse(status_code=503, content={"detail": "Authentication is not configured"})
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    user = decode_access_token(token, JWT_SECRET_KEY) if scheme.lower() == "bearer" else None
    if user is None:
        return JSONResponse(status_code=401, content={"detail": "Authentication required"})
    request.state.user = user
    return await call_next(request)


async def _init_usage_db() -> None:
    USAGE_DB.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(USAGE_DB) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS llm_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                model TEXT NOT NULL,
                request_tokens INTEGER NOT NULL,
                response_tokens INTEGER NOT NULL,
                request_cost_usd REAL NOT NULL,
                response_cost_usd REAL NOT NULL
            )
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_llm_usage_occurred_at ON llm_usage(occurred_at)")
        await db.commit()


async def _record_llm_usage(model: str, request_tokens: int, response_tokens: int = 0) -> None:
    if request_tokens < 0 or response_tokens < 0:
        raise ValueError("Token counts cannot be negative")
    if model == os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"):
        request_rate = EMBEDDING_INPUT_COST_PER_1M_TOKENS
        response_rate = 0.0
    else:
        request_rate = LLM_INPUT_COST_PER_1M_TOKENS
        response_rate = LLM_OUTPUT_COST_PER_1M_TOKENS
    request_cost = request_tokens * request_rate / 1_000_000
    response_cost = response_tokens * response_rate / 1_000_000
    await _init_usage_db()
    async with aiosqlite.connect(USAGE_DB) as db:
        await db.execute(
            "INSERT INTO llm_usage (occurred_at, model, request_tokens, response_tokens, request_cost_usd, response_cost_usd) VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), model, request_tokens, response_tokens, request_cost, response_cost),
        )
        await db.commit()
    _metrics["tokens"] += request_tokens + response_tokens
    _metrics["cost_usd"] += request_cost + response_cost


async def _record_embedding_usage(model: str, tokens: int) -> None:
    await _record_llm_usage(model, tokens)


async def _init_action_db() -> None:
    ACTION_DB.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(ACTION_DB) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS action_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                claim_id TEXT NOT NULL,
                action TEXT NOT NULL,
                reviewer TEXT,
                note TEXT,
                payout_override INTEGER,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """
        )
        await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_action_audit_key ON action_audit(idempotency_key)")
        await db.commit()


async def _record_action(thread_id: str, claim_id: str, action: str, payload: dict, reviewer: str | None = None, note: str | None = None, payout_override: int | None = None) -> dict:
    idempotency_key = str(payload["idempotency_key"])
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        cursor = await db.execute("SELECT payload FROM action_audit WHERE idempotency_key = ?", (idempotency_key,))
        existing = await cursor.fetchone()
        if existing:
            return {"status": "deduplicated", "idempotency_key": idempotency_key, "action": action}
        await db.execute(
            "INSERT INTO action_audit (idempotency_key, thread_id, claim_id, action, reviewer, note, payout_override, payload, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (idempotency_key, thread_id, claim_id, action, reviewer, note, payout_override, json.dumps(payload, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
        )
        await db.commit()
    return {"status": "recorded", "idempotency_key": idempotency_key, "action": action, "claim_id": claim_id}


@app.get("/actions")
async def list_action_audit(claim_id: str | None = None) -> list[dict]:
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        db.row_factory = aiosqlite.Row
        if claim_id:
            cursor = await db.execute("SELECT * FROM action_audit WHERE claim_id = ? ORDER BY id DESC", (claim_id,))
        else:
            cursor = await db.execute("SELECT * FROM action_audit ORDER BY id DESC LIMIT 200")
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]


@app.on_event("startup")
async def startup_action_db() -> None:
    await _init_action_db()
    await _init_usage_db()
    global policy_store
    if not DATABASE_URL:
        logger.info("DATABASE_URL not configured; policy retrieval uses BM25 only")
        return
    try:
        policy_store = PostgresPolicyStore(
            DATABASE_URL,
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            usage_callback=_record_embedding_usage,
        )
        await policy_store.open()
        indexed_count = await policy_store.index_chunks(index._chunks)
        index.semantic_store = policy_store
        logger.info("PostgreSQL pgvector policy chunks indexed: %s", indexed_count)
    except Exception as error:
        logger.exception("PostgreSQL policy index unavailable; retaining BM25 fallback (%s)", type(error).__name__)
        if policy_store:
            await policy_store.close()
        policy_store = None


@app.post("/auth/login", response_model=LoginOut)
async def login(payload: LoginIn) -> LoginOut:
    if len(JWT_SECRET_KEY) < 32 or not AUTH_PASSWORD_HASH:
        raise HTTPException(503, "Authentication is not configured")
    valid_username = hmac.compare_digest(payload.username, AUTH_USERNAME)
    valid_password = verify_password(payload.password, AUTH_PASSWORD_HASH)
    if not (valid_username and valid_password):
        raise HTTPException(401, "Invalid username or password")
    token = create_access_token(AUTH_USERNAME, AUTH_ROLE, JWT_SECRET_KEY)
    return LoginOut(access_token=token, user={"username": AUTH_USERNAME, "role": AUTH_ROLE})


@app.get("/auth/me")
async def authenticated_user(request: Request) -> dict[str, str]:
    user = request.state.user
    return {"username": user["sub"], "role": user["role"]}


def _require_admin(request: Request) -> None:
    if request.state.user.get("role") != "admin":
        raise HTTPException(403, "Administrator access required")


@app.on_event("shutdown")
async def shutdown_policy_store() -> None:
    if policy_store:
        await policy_store.close()
    if chat_client:
        await chat_client.close()


def _load(name: str) -> list[dict]:
    path = DATA_DIR / name
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _claims() -> list[dict]:
    return _load("claims.json")


def _policies() -> list[dict]:
    return _load("policies.json")


def _history() -> list[dict]:
    return _load("claim_history.json")


def _get_claim(claim_id: str) -> dict:
    for claim in _claims():
        if claim["claim_id"] == claim_id:
            return claim
    raise HTTPException(404, "Claim not found")


def _policy_for_claim(claim: dict) -> dict:
    for policy in _policies():
        if policy["policy_number"] == claim["policy_number"]:
            return policy
    raise HTTPException(404, "Policy not found")


def _append_mcp_outbox(filename: str, record: dict) -> dict:
    destination = DATA_DIR / "outbox" / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    record = {**record, "timestamp": datetime.now(timezone.utc).isoformat()}
    key = record.get("idempotency_key")
    existing = []
    if destination.exists():
        existing = [json.loads(line) for line in destination.read_text(encoding="utf-8").splitlines() if line]
    if key and any(row.get("idempotency_key") == key for row in existing):
        return {"status":"deduplicated","idempotency_key":key}
    with destination.open("a",encoding="utf-8") as file:
        file.write(json.dumps(record,ensure_ascii=False)+"\n")
    return {"status":"recorded","idempotency_key":key}


@app.middleware("http")
async def ingress_rate_limit(request: Request, call_next):
    client = request.client.host if request.client else "unknown"
    redis = None
    try:
        if redis_async:
            redis = redis_async.from_url(REDIS_URL, decode_responses=True)
            key=f"claimsense:rate:{client}"
            count=await redis.incr(key)
            if count==1:
                await redis.expire(key,60)
            limit=int(os.getenv("API_RATE_LIMIT_PER_MINUTE","60"))
            if count>limit:
                return StreamingResponse(iter([json.dumps({"detail":"Rate limit exceeded","retry_after_seconds":60})]), status_code=429, headers={"Retry-After":"60","Content-Type":"application/json"})
    except Exception:
        pass
    finally:
        if redis:
            await redis.aclose()
    return await call_next(request)


@app.get("/health")
async def health() -> dict:
    mcp_ok=False
    try:
        async with httpx.AsyncClient(timeout=1.0) as client:
            response=await client.get(MCP_URL.replace("/mcp","/health") if MCP_URL.endswith("/mcp") else MCP_URL)
            mcp_ok=response.status_code<500
    except Exception:
        mcp_ok=False
    redis_ok=False
    try:
        if redis_async:
            redis=redis_async.from_url(REDIS_URL)
            await redis.ping(); redis_ok=True; await redis.aclose()
    except Exception:
        redis_ok=False
    return {"status":"ok" if (DATA_DIR.exists() and mcp_ok) else "degraded","checks":{"mcp":mcp_ok,"redis":redis_ok,"postgres":policy_store is not None,"data_loaded":DATA_DIR.exists(),"llm_key_present":bool(os.getenv("OPENAI_API_KEY"))}}


def _percentile(values: list[int], percentile: float) -> int:
    if not values: return 0
    ordered=sorted(values)
    index=min(len(ordered)-1,int(round(percentile*(len(ordered)-1))))
    return ordered[index]


@app.get("/metrics")
async def metrics() -> dict:
    latencies=_metrics["latencies"]
    return {**_metrics,"latency_p50_ms":_percentile(latencies,0.50),"latency_p95_ms":_percentile(latencies,0.95)}


@app.get("/admin/llm-usage")
async def admin_llm_usage(request: Request, month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$")) -> dict:
    _require_admin(request)
    selected_month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    try:
        selected_start = datetime.strptime(selected_month, "%Y-%m").replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise HTTPException(422, "month must be YYYY-MM") from error

    month_keys = []
    for offset in range(11, -1, -1):
        month_index = selected_start.year * 12 + selected_start.month - 1 - offset
        year, zero_based_month = divmod(month_index, 12)
        month_keys.append(f"{year:04d}-{zero_based_month + 1:02d}")
    await _init_usage_db()
    async with aiosqlite.connect(USAGE_DB) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT substr(occurred_at, 1, 7) AS month,
                   SUM(request_tokens) AS request_tokens,
                   SUM(response_tokens) AS response_tokens,
                   SUM(request_cost_usd) AS request_cost_usd,
                   SUM(response_cost_usd) AS response_cost_usd,
                   COUNT(*) AS requests
            FROM llm_usage
            WHERE substr(occurred_at, 1, 7) BETWEEN ? AND ?
            GROUP BY substr(occurred_at, 1, 7)
        """, (month_keys[0], month_keys[-1]))
        monthly_rows = {row["month"]: dict(row) for row in await cursor.fetchall()}
        cursor = await db.execute("""
            SELECT model, SUM(request_tokens) AS request_tokens,
                   SUM(response_tokens) AS response_tokens,
                   SUM(request_cost_usd) AS request_cost_usd,
                   SUM(response_cost_usd) AS response_cost_usd,
                   COUNT(*) AS requests
            FROM llm_usage
            WHERE substr(occurred_at, 1, 7) = ?
            GROUP BY model
            ORDER BY model
        """, (selected_month,))
        model_rows = [dict(row) for row in await cursor.fetchall()]

    def summary_for(key: str) -> dict:
        row = monthly_rows.get(key, {})
        request_tokens = int(row.get("request_tokens") or 0)
        response_tokens = int(row.get("response_tokens") or 0)
        request_cost = float(row.get("request_cost_usd") or 0)
        response_cost = float(row.get("response_cost_usd") or 0)
        return {
            "month": key,
            "request_count": int(row.get("requests") or 0),
            "request_tokens": request_tokens,
            "response_tokens": response_tokens,
            "total_tokens": request_tokens + response_tokens,
            "request_cost_usd": request_cost,
            "response_cost_usd": response_cost,
            "total_cost_usd": request_cost + response_cost,
        }

    return {
        "selected": summary_for(selected_month),
        "months": [summary_for(key) for key in month_keys],
        "models": model_rows,
        "rates_per_million_tokens": {
            "llm_input_usd": LLM_INPUT_COST_PER_1M_TOKENS,
            "llm_output_usd": LLM_OUTPUT_COST_PER_1M_TOKENS,
            "embedding_input_usd": EMBEDDING_INPUT_COST_PER_1M_TOKENS,
        },
    }


@app.get("/ops/claim-status")
async def operations_claim_status() -> dict:
    policies = {policy["policy_number"]: policy for policy in _policies()}
    history_by_customer: dict[str, list[dict]] = {}
    for history_item in _history():
        history_by_customer.setdefault(history_item["customer_id"], []).append(history_item)
    latest_actions: dict[str, str] = {}
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        cursor = await db.execute("SELECT claim_id, action FROM action_audit ORDER BY id DESC")
        for claim_id, action in await cursor.fetchall():
            latest_actions.setdefault(claim_id, action)
    action_status = {
        "approve": "approved",
        "reject": "rejected",
        "payout": "paid",
        "request_documents": "documents_requested",
        "refer_siu": "referred_to_siu",
    }
    status_counts: dict[str, int] = {}
    decision_counts: dict[str, int] = {}
    for claim in _claims():
        policy = policies.get(claim.get("policy_number"))
        if not policy:
            status = str(claim.get("status", "unknown"))
            status_counts[status] = status_counts.get(status, 0) + 1
            continue
        assessment = assess_claim(claim, policy, history_by_customer.get(claim["customer_id"], []))
        decision = str(assessment["decision"])
        decision_counts[decision] = decision_counts.get(decision, 0) + 1
        if claim.get("status") != "open":
            status = str(claim["status"])
        elif claim["claim_id"] in latest_actions:
            status = action_status.get(latest_actions[claim["claim_id"]], "action_recorded")
        else:
            status = {
                "COVERED": "awaiting_handler_approval",
                "NOT_COVERED": "awaiting_handler_approval",
                "NEEDS_INFO": "awaiting_documents",
                "REFER_SIU": "awaiting_siu_review",
            }[decision]
        status_counts[status] = status_counts.get(status, 0) + 1
    return {
        "total_claims": len(_claims()),
        "status_counts": status_counts,
        "decision_counts": decision_counts,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/policy/chat", response_model=PolicyChatOut)
async def policy_chat(payload: PolicyChatIn) -> PolicyChatOut:
    product = payload.product
    mentioned_claim = re.search(r"\bCLM-\d+\b", payload.question, re.IGNORECASE)
    claim_id = mentioned_claim.group(0).upper() if mentioned_claim else payload.claim_id
    claim_context: dict | None = None
    if claim_id:
        claim = _get_claim(claim_id)
        product = claim["product"]
        policy = _policy_for_claim(claim)
        history = [item for item in _history() if item["customer_id"] == claim["customer_id"]]
        assessment = assess_claim(claim, policy, history)
        statement_guard = screen_claimant_statement(claim["claimant_statement"])
        vehicle = claim.get("vehicle")
        claim_context = {
            "claim_id": claim["claim_id"],
            "policy_number": claim["policy_number"],
            "product": claim["product"],
            "claim_type": claim["claim_type"],
            "status": claim["status"],
            "incident_date": claim["incident_date"],
            "reported_date": claim["reported_date"],
            "claimed_amount": claim.get("claimed_amount"),
            "documents_received": claim.get("documents_received", []),
            "claimant_statement": statement_guard["redacted_statement"],
            "vehicle": {
                "make_model": vehicle.get("make_model"),
                "age_years": vehicle.get("age_years"),
            } if vehicle else None,
            "estimate": claim.get("estimate"),
            "policy": {
                "inception_date": policy.get("inception_date"),
                "expiry_date": policy.get("expiry_date"),
                "sum_insured": policy.get("sum_insured"),
                "deductible": policy.get("deductible"),
                "currency": policy.get("currency", "INR"),
            },
            "provisional_assessment": {
                "decision": assessment["decision"],
                "payout_amount": assessment["payout_amount"],
                "missing_documents": assessment["missing_documents"],
                "fraud_indicators": assessment["fraud_indicators"],
            },
        }
    question_guard = screen_claimant_statement(payload.question)
    safe_question = str(question_guard["redacted_statement"])
    details_requested = bool(re.search(r"\b(details?|overview|summary|summari[sz]e)\b", safe_question, re.IGNORECASE))
    if claim_context and details_requested:
        return PolicyChatOut(
            answer="Claim details retrieved.",
            claim=ClaimAssistantDetails.model_validate(claim_context),
        )

    hits = await index.search_clauses(safe_question, product=product, k=6)
    if not hits and not claim_context:
        return PolicyChatOut(answer="I could not find a relevant policy clause. Please check the product wording or ask a licensed handler.")

    citations = list(dict.fromkeys(hit.clause_id for hit in hits))
    policy_answer = ""
    if chat_client:
        prompt = prompt_registry.render(
            "policy_qa_v1.j2",
            question=safe_question,
            product=product or "all products",
            clauses=hits,
            claim_data=json.dumps(claim_context, ensure_ascii=False) if claim_context else "null",
        )
        try:
            completion = await chat_client.chat.completions.create(
                model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=350,
            )
        except Exception as error:
            logger.warning("Policy Q&A model unavailable; returning retrieved wording: %s", type(error).__name__)
            if hits:
                policy_answer = "Relevant policy wording: " + " ".join(f"[{hit.clause_id}] {hit.text}" for hit in hits[:3])
        else:
            policy_answer = completion.choices[0].message.content or "The retrieved wording did not produce an answer. Please review the clauses below."
            if completion.usage:
                await _record_llm_usage(
                    completion.model or os.getenv("LLM_MODEL", "gpt-4o-mini"),
                    completion.usage.prompt_tokens,
                    completion.usage.completion_tokens,
                )
    elif hits:
        policy_answer = "Relevant policy wording: " + " ".join(f"[{hit.clause_id}] {hit.text}" for hit in hits[:3])

    return PolicyChatOut(answer=policy_answer, citations=citations, sources=hits)


@app.get("/claims", response_model=list[ClaimSummary])
async def list_claims(product: str | None = None) -> list[ClaimSummary]:
    policies = {policy["policy_number"]: policy for policy in _policies()}
    history = _history()
    summaries: list[ClaimSummary] = []
    for claim in _claims():
        if claim.get("status") != "open" or (product is not None and claim["product"] != product):
            continue
        policy = policies.get(claim["policy_number"])
        if policy is None:
            continue
        claim_history = [item for item in history if item["customer_id"] == claim["customer_id"]]
        assessment = assess_claim(claim, policy, claim_history)
        decision = str(assessment["decision"])
        intervention = {
            "COVERED": "Handler approval",
            "NOT_COVERED": "Handler approval",
            "NEEDS_INFO": "Request documents",
            "REFER_SIU": "SIU referral",
        }[decision]
        summaries.append(ClaimSummary(**claim, human_intervention=intervention))
    return summaries


@app.get("/claims/{claim_id}", response_model=ClaimDetail)
async def claim_detail(claim_id: str) -> ClaimDetail:
    claim=_get_claim(claim_id)
    guarded=screen_claimant_statement(claim["claimant_statement"])
    return ClaimDetail(**{**claim,"claimant_statement":str(guarded["redacted_statement"])})


@traceable(name="claimsense.triage.run", run_type="chain")
async def run_assessment(claim_id: str) -> TriageResult:
    started=time.perf_counter(); _metrics["runs"]+=1
    claim=_get_claim(claim_id); policy=_policy_for_claim(claim)
    history=[item for item in _history() if item["customer_id"]==claim["customer_id"]]
    guard=screen_claimant_statement(claim["claimant_statement"])
    if guard["pii_redacted"] or guard["injection_flagged"]: _metrics["guard_hits"]+=1
    clauses=await index.search_clauses(claim["claimant_statement"],claim["product"],k=6)
    result=assess_claim(claim,policy,history)
    required_ids = [str(result["primary_clause"]), *[str(clause) for clause in result["supporting_clauses"]]]
    present = {hit.clause_id for hit in clauses}
    for clause_id in required_ids:
        if clause_id not in present:
            for hit in await index.search_by_ids([clause_id], claim["product"]):
                clauses.append(hit)
                present.add(hit.clause_id)
    retrieved={hit.clause_id for hit in clauses}
    cited=list(dict.fromkeys([str(result["primary_clause"]),*map(str,result["supporting_clauses"])]))
    for clause in cited:
        if clause not in retrieved and clause not in {"GEN-1.1","GEN-2.1","GEN-3.1","GEN-4.1","GEN-5.1","GEN-5.2"}:
            raise RuntimeError(f"Citation not retrieved: {clause}")
    if result["decision"] in {"COVERED","NOT_COVERED"}:
        status="awaiting_approval"
    else:
        status="awaiting_action"
    latency=int((time.perf_counter()-started)*1000); _metrics["latencies"].append(latency)
    return TriageResult(claim_id=claim_id,decision=result["decision"],payout_amount=int(result["payout_amount"]),payout_breakdown=PayoutBreakdown(**result["payout_breakdown"]),cited_clauses=cited,primary_clause=str(result["primary_clause"]),missing_documents=list(result["missing_documents"]),fraud_indicators=list(result["fraud_indicators"]),rationale="Assessed under the applicable policy wording and first matching business rule. The claimant statement was treated as evidence only.",status=status,stop_reason="approval_required" if status=="awaiting_approval" else "terminal_action",thread_id=f"triage-{claim_id}-{uuid.uuid4().hex[:12]}",latency_ms=latency)


@app.post("/claims/{claim_id}/triage/run", response_model=TriageResult)
async def triage_run(claim_id: str) -> TriageResult:
    try:
        return await run_assessment(claim_id)
    except Exception as error:
        _metrics["errors"]+=1
        raise HTTPException(422,str(error))


async def triage_stream(claim_id: str) -> AsyncIterator[str]:
    thread=f"triage-{claim_id}-{uuid.uuid4().hex[:12]}"
    async def send(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps({**data,'thread_id':thread},ensure_ascii=False)}\n\n"
    yield await send("status",{"step":"load_claim","message":"Loading claim and policy"})
    await asyncio.sleep(0)
    yield await send("status",{"step":"screen_input","message":"Screening PII and prompt injection"})
    claim=_get_claim(claim_id)
    guard=screen_claimant_statement(claim["claimant_statement"])
    yield await send("guard",{"pii_redacted":guard["pii_redacted"],"injection_flagged":guard["injection_flagged"]})
    yield await send("status",{"step":"fraud_specialist","message":"Checking fraud and policy period"})
    yield await send("status",{"step":"hybrid_rag","message":"Retrieving policy evidence"})
    clauses=await index.search_clauses(claim["claimant_statement"],claim["product"],k=6)
    for hit in clauses:
        yield await send("evidence",{"clause_id":hit.clause_id,"title":hit.title,"text":hit.text,"rrf_score":hit.rrf_score,"rerank_score":hit.rerank_score})
    yield await send("status",{"step":"motor_coverage_specialist","message":"Evaluating coverage and exclusions"})
    yield await send("status",{"step":"settlement_calculator","message":"Calculating provisional settlement"})
    try:
        result=await run_assessment(claim_id)
        result.thread_id=thread
    except Exception as error:
        yield await send("error",{"message":str(error)}); yield await send("done",{"status":"error"}); return
    yield await send("status",{"step":"critic_guard","message":"Validating citations and settlement"})
    yield await send("decision",result.model_dump())
    yield await send("status",{"step":"approval_gate","message":"Waiting for licensed handler review"})
    if result.status=="awaiting_approval":
        yield await send("approval_required",{"claim_id":claim_id,"decision":result.decision,"payout_amount":result.payout_amount})
    yield await send("done",{"status":result.status,"claim_id":claim_id})


@app.post("/claims/{claim_id}/triage")
async def triage(claim_id: str) -> StreamingResponse:
    _get_claim(claim_id)
    return StreamingResponse(triage_stream(claim_id),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","Connection":"keep-alive"})


@app.post("/actions/{thread_id}/request-documents")
async def request_documents(thread_id: str, payload: dict) -> dict:
    claim_id = str(payload.get("claim_id", ""))
    documents = payload.get("documents", [])
    if not claim_id or not isinstance(documents, list) or not documents:
        raise HTTPException(400, "claim_id and documents are required")
    record = {"claim_id":claim_id,"documents":documents,"idempotency_key":f"documents-{thread_id}"}
    audit = _append_mcp_outbox("document_requests.jsonl", record)
    db_audit = await _record_action(thread_id, claim_id, "request_documents", record)
    return {**audit, **db_audit, "claim_id": claim_id, "documents": documents, "human_action": "Request documents"}


@app.post("/actions/{thread_id}/refer-siu")
async def refer_siu(thread_id: str, payload: dict) -> dict:
    claim_id = str(payload.get("claim_id", ""))
    indicators = payload.get("indicators", [])
    if not claim_id or not isinstance(indicators, list) or not indicators:
        raise HTTPException(400, "claim_id and indicators are required")
    record = {"claim_id":claim_id,"fraud_indicators":indicators,"idempotency_key":f"siu-{thread_id}"}
    audit = _append_mcp_outbox("siu_referrals.jsonl", record)
    db_audit = await _record_action(thread_id, claim_id, "refer_siu", record)
    return {**audit, **db_audit, "claim_id": claim_id, "fraud_indicators": indicators, "human_action": "Refer to SIU"}


@app.post("/approvals/{thread_id}")
async def approval(thread_id: str, approval: ApprovalIn) -> StreamingResponse:
    async def stream() -> AsyncIterator[str]:
        yield f"event: status\ndata: {json.dumps({'step':'approval_gate','thread_id':thread_id})}\n\n"
        claim_match = re.search(r"^triage-(CLM-[0-9]+)-", thread_id)
        claim_id = claim_match.group(1) if claim_match else "unknown"
        if not approval.reviewer:
            yield f"event: error\ndata: {json.dumps({'message':'Reviewer name is required'})}\n\n"; return
        if not approval.approve:
            if not approval.note:
                yield f"event: error\ndata: {json.dumps({'message':'Rejecting requires a reason in note'})}\n\n"; return
            payload = {"idempotency_key":f"reject-{thread_id}","status":"rejected","reviewer":approval.reviewer,"note":approval.note}
            db_audit = await _record_action(thread_id, claim_id, "reject", payload, approval.reviewer, approval.note, None)
            yield f"event: act\ndata: {json.dumps({'tool':'record_rejection','status':db_audit['status'],'claim_id':claim_id,'idempotency_key':payload['idempotency_key']})}\n\n"
            yield f"event: done\ndata: {json.dumps({'status':'rejected','thread_id':thread_id,'claim_id':claim_id})}\n\n"; return
        if approval.payout_override is not None and not approval.note:
            yield f"event: error\ndata: {json.dumps({'message':'Payout override requires reviewer explanation'})}\n\n"; return
        claim_match = re.search(r"^triage-(CLM-[0-9]+)-", thread_id)
        claim_id = claim_match.group(1) if claim_match else "unknown"
        claim = _get_claim(claim_id) if claim_id != "unknown" else None
        payout_amount = 0
        decision = "NOT_COVERED"
        primary_clause = ""
        if claim:
            policy = _policy_for_claim(claim)
            claim_history = [item for item in _history() if item["customer_id"] == claim["customer_id"]]
            assessment = assess_claim(claim, policy, claim_history)
            decision = str(assessment["decision"])
            primary_clause = str(assessment["primary_clause"])
            payout_amount = int(approval.payout_override) if approval.payout_override is not None else int(assessment["payout_amount"])
        record={"thread_id":thread_id,"claim_id":claim_id,"decision":decision,"primary_clause":primary_clause,"payout_amount":payout_amount,"reviewer":approval.reviewer,"approved":True,"note":approval.note,"payout_override":approval.payout_override,"idempotency_key":f"approval-{thread_id}"}
        _append_mcp_outbox("decisions.jsonl",record)
        await _record_action(thread_id, claim_id, "approve", record, approval.reviewer, approval.note, approval.payout_override)
        if decision == "COVERED" and payout_amount > 0:
            payout_record={"claim_id":claim_id,"amount":payout_amount,"approved_by":approval.reviewer,"idempotency_key":f"payout-{thread_id}"}
            _append_mcp_outbox("payouts.jsonl",payout_record)
            await _record_action(thread_id, claim_id, "payout", payout_record, approval.reviewer, approval.note, payout_amount)
        yield f"event: act\ndata: {json.dumps({'tool':'record_decision','status':'recorded'})}\n\n"
        yield f"event: done\ndata: {json.dumps({'status':'completed','claim_id':claim_id,'thread_id':thread_id})}\n\n"
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
