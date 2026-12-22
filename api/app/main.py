from __future__ import annotations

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
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from langsmith import traceable
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from openai import AsyncOpenAI

try:
    import redis.asyncio as redis_async
except ImportError:
    redis_async = None

from .agent import AgentState, build_claimsense_graph
from .auth import create_access_token, decode_access_token, verify_password
from .contracts import (
    ApprovalIn,
    ClaimAssistantDetails,
    ClaimDetail,
    ClaimSummary,
    LoginIn,
    LoginOut,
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
MAX_COST_USD_PER_CLAIM = float(os.getenv("MAX_COST_USD_PER_CLAIM", "0.02"))
MAX_STEPS = int(os.getenv("MAX_STEPS", "12"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
MAX_POLICY_CHAT_COMPLETION_TOKENS = 350
MAX_POLICY_CHAT_PROMPT_BYTES = 10_000
MAX_CLAIMANT_QUERY_CHARS = 4_000
MAX_EMBEDDING_INPUT_BYTES = min(
    MAX_CLAIMANT_QUERY_CHARS * 4,
    int(MAX_COST_USD_PER_CLAIM * 1_000_000 / EMBEDDING_INPUT_COST_PER_1M_TOKENS)
    if EMBEDDING_INPUT_COST_PER_1M_TOKENS > 0 else MAX_CLAIMANT_QUERY_CHARS * 4,
)
if MAX_COST_USD_PER_CLAIM <= 0 or MAX_STEPS <= 0:
    raise ValueError("MAX_COST_USD_PER_CLAIM and MAX_STEPS must be positive")
logger = logging.getLogger(__name__)

app = FastAPI(title="ClaimSense Triage Copilot", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
index = ClauseIndex(DATA_DIR)
prompt_registry = PromptRegistry()
policy_store: PostgresPolicyStore | None = None
chat_client = AsyncOpenAI(
    api_key=os.getenv("OPENAI_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
    timeout=LLM_TIMEOUT_SECONDS,
    max_retries=LLM_MAX_RETRIES,
) if os.getenv("OPENAI_API_KEY") else None
_metrics = {"runs":0,"errors":0,"guard_hits":0,"tokens":0,"cost_usd":0.0,"latencies":[],"rate_limit_waits":0,"retries":0}
ACTION_DB = DATA_DIR / "actions.sqlite3"
USAGE_DB = DATA_DIR / "llm_usage.sqlite3"
GRAPH_DB = DATA_DIR / "langgraph_checkpoints.sqlite3"
claim_graph = None
graph_checkpointer_context = None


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


def _limit_utf8(value: str, max_bytes: int) -> str:
    return value.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


def _estimated_policy_chat_cost(prompt: str, embedding_query: str) -> float:
    prompt_bytes = len(prompt.encode("utf-8"))
    embedding_bytes = len(embedding_query.encode("utf-8"))
    input_cost = prompt_bytes * LLM_INPUT_COST_PER_1M_TOKENS
    output_cost = MAX_POLICY_CHAT_COMPLETION_TOKENS * LLM_OUTPUT_COST_PER_1M_TOKENS
    embedding_cost = embedding_bytes * EMBEDDING_INPUT_COST_PER_1M_TOKENS
    return (input_cost + output_cost + embedding_cost) / 1_000_000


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
        await db.execute("""
            CREATE TABLE IF NOT EXISTS claim_freezes (
                claim_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                action TEXT NOT NULL,
                reviewer TEXT,
                note TEXT,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            INSERT INTO claim_freezes (claim_id, thread_id, action, reviewer, note, created_at)
            SELECT action_audit.claim_id, action_audit.thread_id, action_audit.action,
                   action_audit.reviewer, action_audit.note, action_audit.created_at
            FROM action_audit
            WHERE action_audit.action IN ('approve', 'edit', 'reject', 'request_documents', 'refer_siu')
              AND action_audit.id = (
                  SELECT MIN(first_action.id)
                  FROM action_audit AS first_action
                  WHERE first_action.claim_id = action_audit.claim_id
                    AND first_action.action IN ('approve', 'edit', 'reject', 'request_documents', 'refer_siu')
              )
            ON CONFLICT(claim_id) DO NOTHING
        """)
        await db.commit()


async def _get_claim_freeze(claim_id: str) -> dict | None:
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT claim_id, thread_id, action, reviewer, note, created_at FROM claim_freezes WHERE claim_id = ?",
            (claim_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


async def _freeze_claim_action(
    thread_id: str,
    claim_id: str,
    action: str,
    reviewer: str | None,
    note: str | None,
) -> dict:
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        await db.execute("BEGIN IMMEDIATE")
        cursor = await db.execute(
            "SELECT claim_id, thread_id, action, reviewer, note, created_at FROM claim_freezes WHERE claim_id = ?",
            (claim_id,),
        )
        existing = await cursor.fetchone()
        if existing:
            if existing[1] == thread_id and existing[2] == action:
                await db.commit()
                return {
                    "claim_id": existing[0],
                    "thread_id": existing[1],
                    "action": existing[2],
                    "reviewer": existing[3],
                    "note": existing[4],
                    "created_at": existing[5],
                }
            raise HTTPException(409, f"Claim is already frozen after handler action '{existing[2]}'")

        created_at = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO claim_freezes (claim_id, thread_id, action, reviewer, note, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (claim_id, thread_id, action, reviewer, note, created_at),
        )
        await db.commit()
        return {
            "claim_id": claim_id,
            "thread_id": thread_id,
            "action": action,
            "reviewer": reviewer,
            "note": note,
            "created_at": created_at,
        }


async def _release_claim_freeze(thread_id: str, claim_id: str) -> None:
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        await db.execute(
            "DELETE FROM claim_freezes WHERE claim_id = ? AND thread_id = ?",
            (claim_id, thread_id),
        )
        await db.commit()


async def _ensure_claim_not_frozen(claim_id: str) -> None:
    frozen = await _get_claim_freeze(claim_id)
    if frozen:
        raise HTTPException(409, f"Claim is frozen after handler action '{frozen['action']}'")


async def _get_frozen_claim_actions() -> dict[str, str]:
    await _init_action_db()
    async with aiosqlite.connect(ACTION_DB) as db:
        cursor = await db.execute("SELECT claim_id, action FROM claim_freezes")
        return {row[0]: row[1] for row in await cursor.fetchall()}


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
    global policy_store, claim_graph, graph_checkpointer_context
    graph_checkpointer_context = AsyncSqliteSaver.from_conn_string(str(GRAPH_DB))
    checkpointer = await graph_checkpointer_context.__aenter__()
    claim_graph = await build_claimsense_graph(
        checkpointer,
        _load_graph_claim,
        _retrieve_graph_clauses,
        _retrieve_graph_cited_clauses,
        _write_graph_action,
    )
    if not DATABASE_URL:
        logger.info("DATABASE_URL not configured; policy retrieval uses BM25 only")
        return
    try:
        policy_store = PostgresPolicyStore(
            DATABASE_URL,
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            usage_callback=_record_embedding_usage,
            timeout_seconds=LLM_TIMEOUT_SECONDS,
            max_retries=LLM_MAX_RETRIES,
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
    global claim_graph, graph_checkpointer_context
    if policy_store:
        await policy_store.close()
    if chat_client:
        await chat_client.close()
    claim_graph = None
    if graph_checkpointer_context:
        await graph_checkpointer_context.__aexit__(None, None, None)
        graph_checkpointer_context = None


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


async def _call_mcp_tool(tool_name: str, arguments: dict) -> dict:
    headers = {"Authorization": f"Bearer {MCP_DECIDE_TOKEN}"}
    try:
        async with streamablehttp_client(MCP_URL, headers=headers) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
    except Exception as error:
        logger.warning("MCP tool call failed for %s: %s", tool_name, type(error).__name__)
        raise HTTPException(503, f"MCP action tool '{tool_name}' is unavailable") from error
    if result.isError:
        raise HTTPException(502, f"MCP action tool '{tool_name}' rejected the request")
    structured = getattr(result, "structuredContent", None)
    payload = structured.get("result") if isinstance(structured, dict) else None
    if isinstance(payload, dict):
        return payload
    raise HTTPException(502, f"MCP action tool '{tool_name}' returned an invalid response")


async def _freeze_and_call_mcp(
    thread_id: str,
    claim_id: str,
    action: str,
    reviewer: str | None,
    note: str | None,
    tool_name: str,
    arguments: dict,
) -> dict:
    await _freeze_claim_action(thread_id, claim_id, action, reviewer, note)
    try:
        return await _call_mcp_tool(tool_name, arguments)
    except Exception:
        await _release_claim_freeze(thread_id, claim_id)
        raise


def _load_graph_claim(claim_id: str) -> tuple[dict, dict, list[dict]]:
    claim = _get_claim(claim_id)
    policy = _policy_for_claim(claim)
    history = [item for item in _history() if item["customer_id"] == claim["customer_id"]]
    return claim, policy, history


async def _retrieve_graph_clauses(claim: dict) -> list[dict]:
    query = str(claim["claimant_statement"])[:MAX_CLAIMANT_QUERY_CHARS]
    if MAX_EMBEDDING_INPUT_BYTES:
        query = _limit_utf8(query, MAX_EMBEDDING_INPUT_BYTES)
    clauses = await index.search_clauses(
        query,
        product=str(claim["product"]),
        k=6,
        use_semantic=MAX_EMBEDDING_INPUT_BYTES > 0,
    )
    return [clause.model_dump() for clause in clauses]


async def _retrieve_graph_cited_clauses(clause_ids: list[str], product: str) -> list[dict]:
    clauses = await index.search_by_ids(clause_ids, product)
    return [clause.model_dump() for clause in clauses]


async def _write_graph_action(state: AgentState, action: str) -> dict:
    selected = state["selected_action"]
    result = state["result"]
    claim_id = state["claim_id"]
    thread_id = state["thread_id"]
    note = str(selected.get("note", "")).strip()
    reviewer = str(selected.get("reviewer", "")).strip()
    if action in {"approve", "edit", "reject"} and not reviewer:
        raise ValueError("Reviewer name is required")
    if action in {"edit", "reject"} and not note:
        raise ValueError("Editing or rejecting requires a reviewer note")

    if action == "reject":
        payload = {
            "idempotency_key": f"reject-{thread_id}",
            "status": "rejected",
            "reviewer": reviewer,
            "note": note,
        }
        outbox = await _freeze_and_call_mcp(
            thread_id, claim_id, action, reviewer, note, "record_decision", {
                "claim_id": claim_id,
                "decision": "REJECTED",
                "primary_clause": str(result["primary_clause"]),
                "payout_amount": 0,
                "approved_by": reviewer,
                "idempotency_key": payload["idempotency_key"],
            },
        )
        audit = await _record_action(thread_id, claim_id, "reject", payload, reviewer, note)
        return {**audit, "outbox_status": outbox["status"]}

    if action in {"approve", "edit"}:
        payout_override = selected.get("payout_override")
        if action == "edit" and payout_override is None:
            raise ValueError("Editing requires a payout override")
        if action == "approve" and payout_override is not None:
            raise ValueError("Use the edit action for payout overrides")
        payout_amount = int(payout_override) if payout_override is not None else int(result["payout_amount"])
        if payout_amount < 0:
            raise ValueError("Payout override cannot be negative")
        if payout_override is not None and result["decision"] != "COVERED":
            raise ValueError("Only covered claims can have a payout override")
        if payout_override is not None and payout_amount > int(state["policy"]["sum_insured"]):
            raise ValueError("Payout override cannot exceed the policy sum insured")
        record = {
            "thread_id": thread_id,
            "claim_id": claim_id,
            "decision": result["decision"],
            "primary_clause": result["primary_clause"],
            "payout_amount": payout_amount,
            "reviewer": reviewer,
            "approved": True,
            "note": note,
            "payout_override": payout_override,
            "idempotency_key": f"{action}-{thread_id}",
        }
        outbox = await _freeze_and_call_mcp(
            thread_id, claim_id, action, reviewer, note, "record_decision", {
                "claim_id": claim_id,
                "decision": result["decision"],
                "primary_clause": str(result["primary_clause"]),
                "payout_amount": payout_amount,
                "approved_by": reviewer,
                "idempotency_key": record["idempotency_key"],
            },
        )
        audit = await _record_action(thread_id, claim_id, action, record, reviewer, note, payout_override)
        payout_status = None
        if result["decision"] == "COVERED" and payout_amount > 0:
            payout_record = {
                "claim_id": claim_id,
                "amount": payout_amount,
                "approved_by": reviewer,
                "idempotency_key": f"payout-{thread_id}",
            }
            await _call_mcp_tool("issue_payout", payout_record)
            payout_status = await _record_action(
                thread_id,
                claim_id,
                "payout",
                payout_record,
                reviewer,
                note,
                payout_amount,
            )
        return {
            **audit,
            "action": action,
            "outbox_status": outbox["status"],
            "payout_status": payout_status["status"] if payout_status else None,
            "claim_id": claim_id,
            "payout_amount": payout_amount,
        }

    if action == "request_documents":
        documents = list(result["missing_documents"])
        if not documents:
            raise ValueError("There are no missing documents to request")
        record = {
            "claim_id": claim_id,
            "documents": documents,
            "idempotency_key": f"documents-{thread_id}",
        }
        outbox = await _freeze_and_call_mcp(
            thread_id, claim_id, action, reviewer or None, note or None, "request_documents", record,
        )
        audit = await _record_action(thread_id, claim_id, action, record, reviewer or None, note or None)
        return {**audit, "outbox_status": outbox["status"], "documents": documents}

    if action == "refer_siu":
        indicators = list(result["fraud_indicators"])
        record = {
            "claim_id": claim_id,
            "fraud_indicators": indicators,
            "reviewer": reviewer or None,
            "note": note,
            "idempotency_key": f"siu-{thread_id}",
        }
        outbox = await _freeze_and_call_mcp(
            thread_id, claim_id, action, reviewer or None, note or None, "refer_to_siu", {
                "claim_id": claim_id,
                "fraud_indicators": indicators,
                "idempotency_key": record["idempotency_key"],
            },
        )
        audit = await _record_action(thread_id, claim_id, action, record, reviewer or None, note or None)
        return {**audit, "outbox_status": outbox["status"], "fraud_indicators": indicators}

    raise ValueError(f"Unsupported workflow action: {action}")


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
    postgres_ok = not DATABASE_URL or policy_store is not None
    healthy = DATA_DIR.exists() and mcp_ok and redis_ok and postgres_ok
    return {"status":"ok" if healthy else "degraded","checks":{"mcp":mcp_ok,"redis":redis_ok,"postgres":postgres_ok,"data_loaded":DATA_DIR.exists(),"llm_key_present":bool(os.getenv("OPENAI_API_KEY"))}}


def _percentile(values: list[int], percentile: float) -> float:
    if not 0 <= percentile <= 1:
        raise ValueError("percentile must be between 0 and 1")
    if not values:
        return 0
    ordered = sorted(values)
    position = percentile * (len(ordered) - 1)
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    fraction = position - lower_index
    return ordered[lower_index] + (ordered[upper_index] - ordered[lower_index]) * fraction


@app.get("/metrics")
async def metrics() -> dict:
    latencies = _metrics["latencies"]
    return {
        **_metrics,
        "latency_p50_ms": _percentile(latencies, 0.50),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "latency_sample_count": len(latencies),
    }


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
                   COUNT(*) AS requests,
                   SUM(CASE WHEN model = ? THEN 1 ELSE 0 END) AS embedding_requests,
                   SUM(CASE WHEN model <> ? THEN 1 ELSE 0 END) AS chat_completion_requests
            FROM llm_usage
            WHERE substr(occurred_at, 1, 7) BETWEEN ? AND ?
            GROUP BY substr(occurred_at, 1, 7)
        """, (
            os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            month_keys[0],
            month_keys[-1],
        ))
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
        model_rows = [
            {
                **dict(row),
                "type": "embedding" if row["model"] == os.getenv("EMBEDDING_MODEL", "text-embedding-3-small") else "chat_completion",
            }
            for row in await cursor.fetchall()
        ]

    def summary_for(key: str) -> dict:
        row = monthly_rows.get(key, {})
        request_tokens = int(row.get("request_tokens") or 0)
        response_tokens = int(row.get("response_tokens") or 0)
        request_cost = float(row.get("request_cost_usd") or 0)
        response_cost = float(row.get("response_cost_usd") or 0)
        return {
            "month": key,
            "request_count": int(row.get("requests") or 0),
            "embedding_requests": int(row.get("embedding_requests") or 0),
            "chat_completion_requests": int(row.get("chat_completion_requests") or 0),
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
        "edit": "approved",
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
            answer_source="claim_data",
        )

    embedding_query = _limit_utf8(safe_question, MAX_EMBEDDING_INPUT_BYTES) if MAX_EMBEDDING_INPUT_BYTES else ""
    hits = await index.search_clauses(
        embedding_query if MAX_EMBEDDING_INPUT_BYTES else safe_question,
        product=product,
        k=6,
        use_semantic=MAX_EMBEDDING_INPUT_BYTES > 0,
    )
    if not hits and not claim_context:
        return PolicyChatOut(
            answer="I could not find a relevant policy clause. Please check the product wording or ask a licensed handler.",
            answer_source="no_match",
        )

    citations = list(dict.fromkeys(hit.clause_id for hit in hits))
    policy_answer = ""
    answer_source = "retrieval"
    model_used = None
    fallback_reason = None
    if chat_client:
        model_name = os.getenv("LLM_MODEL", "gpt-4o-mini")
        prompt = prompt_registry.render(
            "policy_qa_v1.j2",
            question=safe_question,
            product=product or "all products",
            clauses=hits,
            claim_data=json.dumps(claim_context, ensure_ascii=False) if claim_context else "null",
        )
        projected_cost = _estimated_policy_chat_cost(prompt, embedding_query)
        if len(prompt.encode("utf-8")) > MAX_POLICY_CHAT_PROMPT_BYTES or projected_cost > MAX_COST_USD_PER_CLAIM:
            fallback_reason = "Configured per-run cost limit reached; showing retrieved policy wording instead."
        else:
            try:
                completion = await chat_client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0,
                    max_tokens=MAX_POLICY_CHAT_COMPLETION_TOKENS,
                )
            except Exception as error:
                logger.warning("Policy Q&A model unavailable; returning retrieved wording: %s", type(error).__name__)
                fallback_reason = "Chat model unavailable; showing retrieved policy wording instead."
            else:
                answer_source = "llm"
                model_used = completion.model or model_name
                policy_answer = completion.choices[0].message.content or "The retrieved wording did not produce an answer. Please review the clauses below."
                if completion.usage:
                    await _record_llm_usage(
                        model_used,
                        completion.usage.prompt_tokens,
                        completion.usage.completion_tokens,
                    )
        if fallback_reason:
            if hits:
                policy_answer = "Relevant policy wording: " + " ".join(f"[{hit.clause_id}] {hit.text}" for hit in hits[:3])
            elif claim_context:
                policy_answer = "The chat model is unavailable or over budget, and no relevant wording was retrieved. The structured claim details are shown below."
    elif hits:
        policy_answer = "Relevant policy wording: " + " ".join(f"[{hit.clause_id}] {hit.text}" for hit in hits[:3])
    elif claim_context:
        policy_answer = "No relevant policy wording was retrieved. The structured claim details are shown below."

    return PolicyChatOut(
        answer=policy_answer,
        citations=citations,
        sources=hits,
        answer_source=answer_source,
        model_used=model_used,
        model_fallback_reason=fallback_reason,
    )


@app.get("/claims", response_model=list[ClaimSummary])
async def list_claims(product: str | None = None) -> list[ClaimSummary]:
    policies = {policy["policy_number"]: policy for policy in _policies()}
    history = _history()
    frozen_claim_actions = await _get_frozen_claim_actions()
    summaries: list[ClaimSummary] = []
    for claim in _claims():
        if (
            claim.get("status") != "open"
            or (product is not None and claim["product"] != product)
        ):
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
        frozen_action = frozen_claim_actions.get(claim["claim_id"])
        if frozen_action:
            action_label = {
                "approve": "approved",
                "edit": "approved",
                "reject": "rejected",
                "request_documents": "documents requested",
                "refer_siu": "referred to SIU",
            }[frozen_action]
            intervention = f"Frozen · {action_label}"
        summaries.append(
            ClaimSummary(
                **claim,
                human_intervention=intervention,
                workflow_frozen=frozen_action is not None,
            )
        )
    return summaries


@app.get("/claims/{claim_id}", response_model=ClaimDetail)
async def claim_detail(claim_id: str) -> ClaimDetail:
    claim=_get_claim(claim_id)
    guarded=screen_claimant_statement(claim["claimant_statement"])
    return ClaimDetail(**{**claim,"claimant_statement":str(guarded["redacted_statement"])})


@app.get("/claims/{claim_id}/workflow-status")
async def claim_workflow_status(claim_id: str) -> dict:
    _get_claim(claim_id)
    frozen = await _get_claim_freeze(claim_id)
    return {"claim_id": claim_id, "frozen": frozen is not None, "freeze": frozen}


@traceable(name="claimsense.triage.run", run_type="chain")
async def run_assessment(claim_id: str) -> TriageResult:
    await _ensure_claim_not_frozen(claim_id)
    if claim_graph is None:
        raise HTTPException(503, "LangGraph workflow is not initialized")
    thread_id = f"triage-{claim_id}-{uuid.uuid4().hex[:12]}"
    config = _graph_config(thread_id)
    started = time.perf_counter()
    _metrics["runs"] += 1
    try:
        state = await claim_graph.ainvoke(
            {
                "claim_id": claim_id,
                "thread_id": thread_id,
                "started_at": started,
                "steps": 0,
            },
            config,
        )
    except Exception:
        _metrics["errors"] += 1
        raise
    guard = state.get("guard", {})
    if guard.get("pii_redacted") or guard.get("injection_flagged"):
        _metrics["guard_hits"] += 1
    result = state["result"]
    result["latency_ms"] = int((time.perf_counter() - started) * 1000)
    _metrics["latencies"].append(result["latency_ms"])
    return TriageResult.model_validate(result)


@app.post("/claims/{claim_id}/triage/run", response_model=TriageResult)
async def triage_run(claim_id: str) -> TriageResult:
    _get_claim(claim_id)
    try:
        return await run_assessment(claim_id)
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(422, str(error)) from error


async def triage_stream(claim_id: str) -> AsyncIterator[str]:
    if claim_graph is None:
        yield f"event: error\ndata: {json.dumps({'message': 'LangGraph workflow is not initialized'})}\n\n"
        return
    thread = f"triage-{claim_id}-{uuid.uuid4().hex[:12]}"
    config = _graph_config(thread)
    started = time.perf_counter()
    _metrics["runs"] += 1

    async def send(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps({**data, 'thread_id': thread}, ensure_ascii=False)}\n\n"

    try:
        initial = {
            "claim_id": claim_id,
            "thread_id": thread,
            "started_at": started,
            "steps": 0,
        }
        node_names = {
            "load_claim", "screen_input", "fraud_check", "retrieve_clauses",
            "assess", "settle", "validate_output", "handler_review_gate",
            "document_action_gate", "siu_action_gate", "record_approval",
            "record_rejection", "request_documents", "refer_siu",
        }
        started_nodes: set[str] = set()
        completed_nodes: set[str] = set()
        async for event in claim_graph.astream_events(initial, config, version="v2"):
            node = event.get("metadata", {}).get("langgraph_node")
            event_name = event.get("event")
            if node not in node_names:
                continue
            if event_name == "on_chain_start":
                if node in started_nodes:
                    continue
                started_nodes.add(node)
                yield await send("status", {"step": node, "message": f"Running {node.replace('_', ' ')}"})
            elif event_name == "on_chain_end":
                output = event.get("data", {}).get("output")
                if not isinstance(output, dict) or node in completed_nodes:
                    continue
                completed_nodes.add(node)
                if node == "screen_input":
                    guard = output.get("guard", {})
                    yield await send("guard", {
                        "pii_redacted": guard.get("pii_redacted", False),
                        "injection_flagged": guard.get("injection_flagged", False),
                    })
                elif node == "retrieve_clauses":
                    for clause in output.get("clauses", []):
                        yield await send("evidence", clause)
                elif node == "validate_output" and output.get("result"):
                    yield await send("decision", output["result"])
                elif node in {"record_approval", "record_rejection", "request_documents", "refer_siu"}:
                    yield await send("act", output.get("action_outcome", {}))
                yield await send("node_complete", {"step": node})

        snapshot = await claim_graph.aget_state(config)
        if snapshot.values.get("guard", {}).get("pii_redacted") or snapshot.values.get("guard", {}).get("injection_flagged"):
            _metrics["guard_hits"] += 1
        result = snapshot.values.get("result")
        if not result:
            raise RuntimeError("LangGraph completed without a triage result")
        result["latency_ms"] = int((time.perf_counter() - started) * 1000)
        _metrics["latencies"].append(result["latency_ms"])
        for task in snapshot.tasks:
            for pending_interrupt in task.interrupts:
                yield await send("interrupt", pending_interrupt.value)
                if pending_interrupt.value.get("kind") in {"handler_review", "document_or_siu_action", "siu_action"}:
                    yield await send("approval_required", pending_interrupt.value)
        yield await send("done", {"status": result["status"], "claim_id": claim_id})
    except Exception as error:
        _metrics["errors"] += 1
        yield await send("error", {"message": str(error)})
        yield await send("done", {"status": "error", "claim_id": claim_id})


@app.post("/claims/{claim_id}/triage")
async def triage(claim_id: str) -> StreamingResponse:
    _get_claim(claim_id)
    await _ensure_claim_not_frozen(claim_id)
    return StreamingResponse(triage_stream(claim_id),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","Connection":"keep-alive"})


def _graph_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}


async def _validate_graph_resume(
    thread_id: str,
    selected_action: dict,
    expected_claim_id: str | None = None,
) -> dict:
    if claim_graph is None:
        raise HTTPException(503, "LangGraph workflow is not initialized")
    config = _graph_config(thread_id)
    snapshot = await claim_graph.aget_state(config)
    if not snapshot.values:
        raise HTTPException(404, "Workflow thread was not found")
    if expected_claim_id and snapshot.values.get("claim_id") != expected_claim_id:
        raise HTTPException(400, "Claim does not match the workflow thread")
    interrupts = [
        pending.value
        for task in snapshot.tasks
        for pending in task.interrupts
    ]
    if not interrupts:
        raise HTTPException(409, "Workflow is not waiting for a handler action")
    allowed_actions = set(interrupts[0].get("actions", []))
    action = selected_action.get("action")
    if action not in allowed_actions:
        raise HTTPException(400, f"Action is not valid for this workflow; choose from {', '.join(sorted(allowed_actions))}")
    frozen = await _get_claim_freeze(str(snapshot.values.get("claim_id", "")))
    if frozen and (frozen["thread_id"] != thread_id or frozen["action"] != action):
        raise HTTPException(409, f"Claim is already frozen after handler action '{frozen['action']}'")
    return config


async def _resume_graph_action(
    thread_id: str,
    selected_action: dict,
    expected_claim_id: str | None = None,
) -> dict:
    config = await _validate_graph_resume(thread_id, selected_action, expected_claim_id)
    try:
        return await claim_graph.ainvoke(Command(resume=selected_action), config)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


async def _resume_graph_stream(thread_id: str, selected_action: dict) -> AsyncIterator[str]:
    if claim_graph is None:
        yield f"event: error\ndata: {json.dumps({'message': 'LangGraph workflow is not initialized'})}\n\n"
        return
    config = _graph_config(thread_id)

    async def send(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps({**data, 'thread_id': thread_id}, ensure_ascii=False)}\n\n"

    try:
        config = await _validate_graph_resume(thread_id, selected_action)
        node_names = {
            "record_approval", "record_rejection", "request_documents", "refer_siu",
        }
        started_nodes: set[str] = set()
        completed_nodes: set[str] = set()
        async for event in claim_graph.astream_events(
            Command(resume=selected_action),
            config,
            version="v2",
        ):
            node = event.get("metadata", {}).get("langgraph_node")
            event_name = event.get("event")
            if node not in node_names:
                continue
            if event_name == "on_chain_start":
                if node in started_nodes:
                    continue
                started_nodes.add(node)
                yield await send("status", {"step": node, "message": f"Running {node.replace('_', ' ')}"})
            elif event_name == "on_chain_end":
                if node in completed_nodes:
                    continue
                completed_nodes.add(node)
                output = event.get("data", {}).get("output")
                if isinstance(output, dict):
                    outcome = output.get("action_outcome")
                    if outcome:
                        yield await send("act", outcome)
                yield await send("node_complete", {"step": node})
        snapshot = await claim_graph.aget_state(config)
        outcome = snapshot.values.get("action_outcome", {})
        for task in snapshot.tasks:
            for pending_interrupt in task.interrupts:
                yield await send("interrupt", pending_interrupt.value)
        yield await send("act", outcome)
        yield await send("done", {"status": outcome.get("status", "completed"), "claim_id": snapshot.values.get("claim_id")})
    except HTTPException as error:
        yield await send("error", {"message": error.detail})
        yield await send("done", {"status": "error"})
    except Exception as error:
        logger.exception("LangGraph resume failed for workflow %s", thread_id)
        yield await send("error", {"message": str(error)})
        yield await send("done", {"status": "error"})


@app.post("/workflows/{thread_id}/resume")
async def resume_workflow(thread_id: str, payload: dict, request: Request) -> StreamingResponse:
    action = payload.get("action")
    allowed = {"approve", "edit", "reject", "request_documents", "refer_siu"}
    if action not in allowed:
        raise HTTPException(400, "A supported workflow action is required")
    selected_action = {key: value for key, value in payload.items() if key != "action"}
    selected_action["action"] = action
    selected_action["reviewer"] = request.state.user["sub"]
    return StreamingResponse(
        _resume_graph_stream(thread_id, selected_action),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/actions/{thread_id}/request-documents")
async def request_documents(thread_id: str, payload: dict, request: Request) -> dict:
    claim_id = str(payload.get("claim_id", ""))
    documents = payload.get("documents", [])
    if not claim_id or not isinstance(documents, list) or not documents:
        raise HTTPException(400, "claim_id and documents are required")
    state = await _resume_graph_action(
        thread_id,
        {"action": "request_documents", "reviewer": request.state.user["sub"]},
        claim_id,
    )
    return {**state["action_outcome"], "claim_id": claim_id, "human_action": "Request documents"}


@app.post("/actions/{thread_id}/refer-siu")
async def refer_siu(thread_id: str, payload: dict, request: Request) -> dict:
    claim_id = str(payload.get("claim_id", ""))
    indicators = payload.get("indicators", [])
    if not claim_id or not isinstance(indicators, list) or not indicators:
        raise HTTPException(400, "claim_id and indicators are required")
    state = await _resume_graph_action(
        thread_id,
        {"action": "refer_siu", "reviewer": request.state.user["sub"]},
        claim_id,
    )
    return {**state["action_outcome"], "claim_id": claim_id, "human_action": "Refer to SIU"}


@app.post("/approvals/{thread_id}")
async def approval(thread_id: str, approval: ApprovalIn, request: Request) -> StreamingResponse:
    action = "reject" if not approval.approve else "edit" if approval.payout_override is not None else "approve"
    selected_action = {
        "action": action,
        "reviewer": request.state.user["sub"],
        "note": approval.note,
        "payout_override": approval.payout_override,
    }
    return StreamingResponse(
        _resume_graph_stream(thread_id, selected_action),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
