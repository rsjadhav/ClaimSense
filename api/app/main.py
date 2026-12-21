from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import httpx
import aiosqlite
from langsmith import traceable
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

try:
    import redis.asyncio as redis_async
except ImportError:
    redis_async = None

from .contracts import ApprovalIn, ClaimDetail, ClaimSummary, PayoutBreakdown, TriageResult
from .policy_engine import assess_claim, screen_claimant_statement
from .retrieval import ClauseIndex

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
MCP_URL = os.getenv("MCP_URL", "http://localhost:8001/mcp")
MCP_READ_TOKEN = os.getenv("MCP_READ_TOKEN", "cs_read_scoped_token_2026")
MCP_DECIDE_TOKEN = os.getenv("MCP_DECIDE_TOKEN", "cs_decide_scoped_token_2026")

app = FastAPI(title="ClaimSense Triage Copilot", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
index = ClauseIndex(DATA_DIR)
_metrics = {"runs":0,"errors":0,"guard_hits":0,"tokens":0,"cost_usd":0.0,"latencies":[],"rate_limit_waits":0,"retries":0}
ACTION_DB = DATA_DIR / "actions.sqlite3"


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
    return {"status":"ok" if (DATA_DIR.exists() and mcp_ok) else "degraded","checks":{"mcp":mcp_ok,"redis":redis_ok,"data_loaded":DATA_DIR.exists(),"llm_key_present":bool(os.getenv("OPENAI_API_KEY"))}}


def _percentile(values: list[int], percentile: float) -> int:
    if not values: return 0
    ordered=sorted(values)
    index=min(len(ordered)-1,int(round(percentile*(len(ordered)-1))))
    return ordered[index]


@app.get("/metrics")
async def metrics() -> dict:
    latencies=_metrics["latencies"]
    return {**_metrics,"latency_p50_ms":_percentile(latencies,0.50),"latency_p95_ms":_percentile(latencies,0.95)}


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
    try:
        result=await run_assessment(claim_id)
        result.thread_id=thread
    except Exception as error:
        yield await send("error",{"message":str(error)}); yield await send("done",{"status":"error"}); return
    yield await send("status",{"step":"critic_guard","message":"Validating citations and settlement"})
    yield await send("decision",result.model_dump())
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
