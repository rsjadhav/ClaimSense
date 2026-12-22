from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    FastMCP = None  # type: ignore[assignment,misc]

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
READ_TOKEN = os.getenv("MCP_READ_TOKEN", "cs_read_scoped_token_2026")
DECIDE_TOKEN = os.getenv("MCP_DECIDE_TOKEN", "cs_decide_scoped_token_2026")


def _load(name: str) -> list[dict[str, Any]]:
    path = DATA_DIR / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _append(outbox: str, record: dict[str, Any]) -> dict[str, Any]:
    destination = DATA_DIR / "outbox" / outbox
    destination.parent.mkdir(parents=True, exist_ok=True)
    record = {**record, "timestamp": datetime.now(timezone.utc).isoformat()}
    key = record.get("idempotency_key")
    existing: list[dict[str, Any]] = []
    if destination.exists():
        existing = [json.loads(line) for line in destination.read_text(encoding="utf-8").splitlines() if line]
    if key and any(row.get("idempotency_key") == key for row in existing):
        return {"status":"deduplicated","idempotency_key":key}
    with destination.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"status":"recorded","idempotency_key":key}


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    return auth.removeprefix("Bearer ").strip()


if FastMCP is not None:
    mcp = FastMCP("ClaimSense MCP")

    @mcp.tool()
    async def list_open_claims() -> list[dict[str, Any]]:
        return [claim for claim in _load("claims.json") if claim.get("status") == "open"]

    @mcp.tool()
    async def get_claim(claim_id: str) -> dict[str, Any] | None:
        return next((claim for claim in _load("claims.json") if claim["claim_id"] == claim_id), None)

    @mcp.tool()
    async def get_policy(policy_number: str) -> dict[str, Any] | None:
        return next((policy for policy in _load("policies.json") if policy["policy_number"] == policy_number), None)

    @mcp.tool()
    async def get_claim_history(customer_id: str, before_date: str | None = None) -> list[dict[str, Any]]:
        items = [item for item in _load("claim_history.json") if item["customer_id"] == customer_id]
        if before_date:
            items = [item for item in items if item["date"] < before_date]
        return items

    @mcp.tool()
    async def request_documents(claim_id: str, documents: list[str], idempotency_key: str) -> dict[str, Any]:
        return _append("document_requests.jsonl", {"claim_id":claim_id,"documents":documents,"idempotency_key":idempotency_key})

    @mcp.tool()
    async def refer_to_siu(claim_id: str, fraud_indicators: list[str], idempotency_key: str) -> dict[str, Any]:
        return _append("siu_referrals.jsonl", {"claim_id":claim_id,"fraud_indicators":fraud_indicators,"idempotency_key":idempotency_key})

    @mcp.tool()
    async def record_decision(claim_id: str, decision: str, primary_clause: str, payout_amount: int, approved_by: str, idempotency_key: str) -> dict[str, Any]:
        return _append("decisions.jsonl", {"claim_id":claim_id,"decision":decision,"primary_clause":primary_clause,"payout_amount":payout_amount,"approved_by":approved_by,"idempotency_key":idempotency_key})

    @mcp.tool()
    async def issue_payout(claim_id: str, amount: int, approved_by: str, idempotency_key: str) -> dict[str, Any]:
        return _append("payouts.jsonl", {"claim_id":claim_id,"amount":amount,"approved_by":approved_by,"idempotency_key":idempotency_key})

class ScopeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ").strip()
        if request.method == "POST":
            body = await request.body()
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                payload = {}

            if payload.get("method") == "tools/call":
                tool_name = payload.get("params", {}).get("name", "")
                read_tools = {"list_open_claims", "get_claim", "get_policy", "get_claim_history"}
                decide_tools = {"request_documents", "refer_to_siu", "record_decision", "issue_payout"}
                if tool_name in decide_tools:
                    allowed = token == DECIDE_TOKEN
                    if not allowed:
                        return JSONResponse({"error":{"code":"PERMISSION_DENIED","message":"MCP_DECIDE_TOKEN required","tool":tool_name}}, status_code=403)
                elif tool_name in read_tools:
                    allowed = token in {READ_TOKEN, DECIDE_TOKEN}
                    if not allowed:
                        return JSONResponse({"error":{"code":"PERMISSION_DENIED","message":"MCP_READ_TOKEN required","tool":tool_name}}, status_code=403)
                else:
                    return JSONResponse({"error":{"code":"PERMISSION_DENIED","message":"Tool is not allow-listed","tool":tool_name}}, status_code=403)

        return await call_next(request)


app = mcp.streamable_http_app() if FastMCP is not None else None
if app is not None:
    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.add_route("/health", health, methods=["GET"])
    app.add_middleware(ScopeMiddleware)

if __name__ == "__main__":
    if app is None:
        raise RuntimeError("The mcp package is required")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
