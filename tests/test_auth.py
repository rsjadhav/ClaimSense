import asyncio
import base64
import hashlib
from types import SimpleNamespace

import pytest

from api.app import main
from api.app.auth import create_access_token, decode_access_token, verify_password
from api.app.contracts import LoginIn


def test_login_issues_token_for_configured_user(monkeypatch):
    salt = b"login-test-salt"
    derived = hashlib.scrypt(b"Pass1!2026", salt=salt, n=16384, r=8, p=1, dklen=32)
    password_hash = (
        "scrypt:"
        + base64.urlsafe_b64encode(salt).decode().rstrip("=")
        + ":"
        + base64.urlsafe_b64encode(derived).decode().rstrip("=")
    )
    monkeypatch.setattr(main, "JWT_SECRET_KEY", "unit-test-secret-key-at-least-32-characters")
    monkeypatch.setattr(main, "AUTH_USERNAME", "PolicyHandler")
    monkeypatch.setattr(main, "AUTH_PASSWORD_HASH", password_hash)
    monkeypatch.setattr(main, "AUTH_ROLE", "admin")

    result = asyncio.run(main.login(LoginIn(username="PolicyHandler", password="Pass1!2026")))
    claims = decode_access_token(result.access_token, main.JWT_SECRET_KEY)
    assert claims["sub"] == "PolicyHandler"
    assert claims["role"] == "admin"


def test_jwt_token_is_signed_and_expires():
    token = create_access_token("PolicyHandler", "admin", "test-secret-key-with-at-least-32-characters")
    assert decode_access_token(token, "test-secret-key-with-at-least-32-characters")["sub"] == "PolicyHandler"
    assert decode_access_token(token, "incorrect-secret-key-with-at-least-32-characters") is None
    header, payload, signature = token.split(".")
    tampered_signature = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert (
        decode_access_token(
            f"{header}.{payload}.{tampered_signature}",
            "test-secret-key-with-at-least-32-characters",
        )
        is None
    )


def test_password_hash_verification_uses_scrypt():
    salt = b"unit-test-salt"
    derived = hashlib.scrypt(b"Pass1!2026", salt=salt, n=16384, r=8, p=1, dklen=32)
    encoded = (
        "scrypt:"
        + base64.urlsafe_b64encode(salt).decode().rstrip("=")
        + ":"
        + base64.urlsafe_b64encode(derived).decode().rstrip("=")
    )
    assert verify_password("Pass1!2026", encoded)
    assert not verify_password("incorrect", encoded)


@pytest.mark.asyncio
async def test_usage_summary_reports_monthly_tokens_and_cost(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "USAGE_DB", tmp_path / "usage.sqlite3")
    monkeypatch.setattr(main, "LLM_INPUT_COST_PER_1M_TOKENS", 0.15)
    monkeypatch.setattr(main, "LLM_OUTPUT_COST_PER_1M_TOKENS", 0.60)
    monkeypatch.setattr(main, "EMBEDDING_INPUT_COST_PER_1M_TOKENS", 0.02)
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    request = SimpleNamespace(state=SimpleNamespace(user={"role": "admin"}))

    await main._record_llm_usage("gpt-4o-mini", 1_000_000, 500_000)
    await main._record_llm_usage("text-embedding-3-small", 1_000)
    selected_month = main.datetime.now(main.timezone.utc).strftime("%Y-%m")
    result = await main.admin_llm_usage(request, selected_month)

    assert result["selected"]["request_tokens"] == 1_001_000
    assert result["selected"]["response_tokens"] == 500_000
    assert result["selected"]["total_tokens"] == 1_501_000
    assert result["selected"]["request_count"] == 2
    assert result["selected"]["embedding_requests"] == 1
    assert result["selected"]["chat_completion_requests"] == 1
    assert result["selected"]["request_cost_usd"] == pytest.approx(0.15002)
    assert result["selected"]["response_cost_usd"] == pytest.approx(0.30)
    assert result["selected"]["total_cost_usd"] == pytest.approx(0.45002)
    assert [row["type"] for row in result["models"]] == ["chat_completion", "embedding"]
    assert [row["requests"] for row in result["models"]] == [1, 1]


@pytest.mark.asyncio
async def test_usage_summary_denies_non_admin():
    request = SimpleNamespace(state=SimpleNamespace(user={"role": "handler"}))
    with pytest.raises(main.HTTPException) as error:
        await main.admin_llm_usage(request, "2026-12")
    assert error.value.status_code == 403
