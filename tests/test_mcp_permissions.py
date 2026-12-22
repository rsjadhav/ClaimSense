import asyncio
import json

from starlette.requests import Request
from starlette.responses import Response
from starlette.testclient import TestClient

from mcp_server import server


def test_mcp_health_endpoint_reports_ready():
    response = TestClient(server.app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def _status_for_tool(tool: str, token: str) -> int:
    async def check() -> int:
        body = json.dumps({"method": "tools/call", "params": {"name": tool}}).encode("utf-8")
        received = False

        async def receive() -> dict:
            nonlocal received
            if received:
                return {"type": "http.request", "body": b"", "more_body": False}
            received = True
            return {"type": "http.request", "body": body, "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/mcp",
            "headers": [(b"authorization", f"Bearer {token}".encode("utf-8"))],
            "query_string": b"",
            "server": ("test", 8001),
            "client": ("test", 1234),
            "scheme": "http",
            "http_version": "1.1",
        }
        request = Request(scope, receive)

        async def continue_request(_request: Request) -> Response:
            return Response(status_code=204)

        middleware = server.ScopeMiddleware(lambda _scope, _receive, _send: None)
        response = await middleware.dispatch(request, continue_request)
        return response.status_code

    return asyncio.run(check())


def test_read_scope_cannot_call_any_mcp_write_tool(monkeypatch):
    monkeypatch.setattr(server, "READ_TOKEN", "read-test-token")
    monkeypatch.setattr(server, "DECIDE_TOKEN", "decide-test-token")

    for tool in ("request_documents", "refer_to_siu", "record_decision", "issue_payout"):
        assert _status_for_tool(tool, "read-test-token") == 403
        assert _status_for_tool(tool, "decide-test-token") == 204


def test_read_scope_can_only_access_allow_listed_read_tools(monkeypatch):
    monkeypatch.setattr(server, "READ_TOKEN", "read-test-token")
    monkeypatch.setattr(server, "DECIDE_TOKEN", "decide-test-token")

    assert _status_for_tool("get_claim", "read-test-token") == 204
    assert _status_for_tool("unknown_tool", "decide-test-token") == 403