import asyncio

import pytest
from fastapi import HTTPException

from api.app import main


@pytest.mark.asyncio
async def test_claim_freeze_is_atomic_and_blocks_other_threads(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")

    results = await asyncio.gather(
        main._freeze_claim_action("thread-a", "CLM-TEST-1", "approve", "Handler A", None),
        main._freeze_claim_action("thread-b", "CLM-TEST-1", "reject", "Handler B", "No"),
        return_exceptions=True,
    )

    assert sum(isinstance(result, dict) for result in results) == 1
    conflict = next(result for result in results if isinstance(result, HTTPException))
    assert conflict.status_code == 409
    frozen = await main._get_claim_freeze("CLM-TEST-1")
    assert frozen is not None
    replay = await main._freeze_claim_action(
        frozen["thread_id"],
        "CLM-TEST-1",
        frozen["action"],
        frozen["reviewer"],
        frozen["note"],
    )
    assert replay == frozen


@pytest.mark.asyncio
async def test_existing_handler_actions_are_migrated_to_claim_freezes(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")
    await main._record_action(
        "old-thread",
        "CLM-LEGACY-1",
        "approve",
        {"idempotency_key": "old-approval"},
        "Legacy Handler",
    )

    frozen = await main._get_claim_freeze("CLM-LEGACY-1")

    assert frozen is not None
    assert frozen["thread_id"] == "old-thread"
    assert frozen["action"] == "approve"


@pytest.mark.asyncio
async def test_frozen_claim_cannot_be_triaged_again(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")
    monkeypatch.setattr(main, "_get_claim", lambda claim_id: {"claim_id": claim_id})
    await main._freeze_claim_action("thread-a", "CLM-TEST-2", "request_documents", "Handler", None)

    with pytest.raises(HTTPException) as error:
        await main.triage("CLM-TEST-2")

    assert error.value.status_code == 409
    assert "frozen after handler action" in error.value.detail


@pytest.mark.asyncio
async def test_graph_action_writer_freezes_before_recording_side_effects(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")
    mcp_actions: list[tuple[str, dict]] = []

    async def record_mcp_action(name: str, arguments: dict) -> dict:
        mcp_actions.append((name, arguments))
        return {"status": "recorded"}

    monkeypatch.setattr(main, "_call_mcp_tool", record_mcp_action)
    state = {
        "claim_id": "CLM-TEST-4",
        "thread_id": "thread-action",
        "selected_action": {
            "action": "approve",
            "reviewer": "Authenticated Handler",
            "note": "",
            "payout_override": None,
        },
        "result": {
            "decision": "NOT_COVERED",
            "primary_clause": "MOTOR-4.3",
            "payout_amount": 0,
        },
        "policy": {"sum_insured": 850000},
    }

    outcome = await main._write_graph_action(state, "approve")
    freeze = await main._get_claim_freeze("CLM-TEST-4")

    assert outcome["status"] == "recorded"
    assert freeze is not None
    assert freeze["action"] == "approve"
    assert mcp_actions == [(
        "record_decision",
        {
            "claim_id": "CLM-TEST-4",
            "decision": "NOT_COVERED",
            "primary_clause": "MOTOR-4.3",
            "payout_amount": 0,
            "approved_by": "Authenticated Handler",
            "idempotency_key": "approve-thread-action",
        },
    )]


@pytest.mark.asyncio
async def test_failed_mcp_action_releases_claim_freeze(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")

    async def fail_mcp_action(_name: str, _arguments: dict) -> dict:
        raise HTTPException(503, "MCP unavailable")

    monkeypatch.setattr(main, "_call_mcp_tool", fail_mcp_action)
    state = {
        "claim_id": "CLM-TEST-MCP-FAIL",
        "thread_id": "thread-mcp-fail",
        "selected_action": {
            "action": "approve",
            "reviewer": "Authenticated Handler",
            "note": "",
            "payout_override": None,
        },
        "result": {
            "decision": "NOT_COVERED",
            "primary_clause": "MOTOR-4.3",
            "payout_amount": 0,
        },
        "policy": {"sum_insured": 850000},
    }

    with pytest.raises(HTTPException) as error:
        await main._write_graph_action(state, "approve")

    assert error.value.status_code == 503
    assert await main._get_claim_freeze("CLM-TEST-MCP-FAIL") is None


@pytest.mark.asyncio
async def test_frozen_claim_remains_visible_and_labeled_in_open_claim_queue(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "ACTION_DB", tmp_path / "actions.sqlite3")
    monkeypatch.setattr(
        main,
        "_claims",
        lambda: [{
            "claim_id": "CLM-TEST-3",
            "policy_number": "POLICY-TEST-3",
            "customer_id": "CUSTOMER-TEST-3",
            "status": "open",
            "product": "MOTOR",
            "claim_type": "collision",
            "incident_date": "2026-10-01",
            "reported_date": "2026-10-02",
            "claimant_statement": "Vehicle collision",
            "documents_received": ["repair_estimate", "driving_licence", "registration_certificate"],
            "vehicle": {"age_years": 3.0},
            "estimate": {"parts": 100000, "labour": 20000},
        }],
    )
    monkeypatch.setattr(
        main,
        "_policies",
        lambda: [{
            "policy_number": "POLICY-TEST-3",
            "inception_date": "2026-09-01",
            "expiry_date": "2027-08-31",
            "sum_insured": 850000,
            "deductible": 2500,
        }],
    )
    monkeypatch.setattr(main, "_history", lambda: [])
    await main._freeze_claim_action("thread-a", "CLM-TEST-3", "approve", "Handler", None)

    claims = await main.list_claims()

    assert len(claims) == 1
    assert claims[0].workflow_frozen is True
    assert claims[0].human_intervention == "Frozen · approved"
