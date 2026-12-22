import asyncio
import time

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from api.app.agent import build_claimsense_graph


def _claim(documents: list[str]) -> dict:
    return {
        "claim_id": "CLM-TEST-1",
        "customer_id": "CUS-TEST-1",
        "policy_number": "MOT-TEST-1",
        "product": "MOTOR",
        "claim_type": "collision",
        "incident_date": "2026-10-01",
        "reported_date": "2026-10-02",
        "claimant_statement": "Normal accident",
        "documents_received": documents,
        "vehicle": {"age_years": 3.0},
        "estimate": {"parts": 100000, "labour": 20000},
    }


def _policy() -> dict:
    return {
        "inception_date": "2026-09-01",
        "expiry_date": "2027-08-31",
        "sum_insured": 850000,
        "deductible": 2500,
    }


def test_langgraph_pauses_for_approval_and_resumes_through_action_node(tmp_path):
    async def exercise() -> None:
        claim = _claim(["repair_estimate", "driving_licence", "registration_certificate"])
        actions: list[str] = []

        def load_claim(claim_id: str):
            assert claim_id == claim["claim_id"]
            return claim, _policy(), []

        async def retrieve_clauses(_claim: dict):
            return [{"clause_id": "MOTOR-2.1"}]

        async def retrieve_cited(ids: list[str], _product: str):
            return [{"clause_id": clause_id} for clause_id in ids]

        async def write_action(_state: dict, action: str):
            actions.append(action)
            return {"action": action, "status": "recorded"}

        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "graph.sqlite3")) as saver:
            graph = await build_claimsense_graph(saver, load_claim, retrieve_clauses, retrieve_cited, write_action)
            config = {"configurable": {"thread_id": "triage-test-approval"}}
            observed_nodes: set[str] = set()
            async for event in graph.astream_events(
                {
                    "claim_id": claim["claim_id"],
                    "thread_id": "triage-test-approval",
                    "started_at": time.perf_counter(),
                },
                config,
                version="v2",
            ):
                node = event.get("metadata", {}).get("langgraph_node")
                if event.get("event") == "on_chain_start" and node:
                    observed_nodes.add(node)

            snapshot = await graph.aget_state(config)
            assert snapshot.values["result"]["decision"] == "COVERED"
            assert snapshot.values["result"]["status"] == "awaiting_approval"
            assert {
                "load_claim",
                "screen_input",
                "fraud_check",
                "retrieve_clauses",
                "assess",
                "settle",
                "validate_output",
                "handler_review_gate",
            } <= observed_nodes
            assert snapshot.next == ("handler_review_gate",)
            assert snapshot.tasks[0].interrupts[0].value["actions"] == ["approve", "edit", "reject"]

            resumed = await graph.ainvoke(
                Command(
                    resume={
                        "action": "edit",
                        "reviewer": "Handler",
                        "note": "Updated estimate reviewed",
                        "payout_override": 70000,
                    }
                ),
                config,
            )
            assert resumed["action_outcome"] == {"action": "edit", "status": "recorded"}
            assert actions == ["edit"]
            assert (await graph.aget_state(config)).next == ()

    asyncio.run(exercise())


def test_langgraph_routes_missing_documents_to_a_resumable_multi_action_gate(tmp_path):
    async def exercise() -> None:
        claim = _claim([])

        def load_claim(_claim_id: str):
            return claim, _policy(), []

        async def retrieve_clauses(_claim: dict):
            return []

        async def retrieve_cited(ids: list[str], _product: str):
            return []

        async def write_action(_state: dict, action: str):
            return {"action": action, "status": "recorded"}

        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "graph.sqlite3")) as saver:
            graph = await build_claimsense_graph(saver, load_claim, retrieve_clauses, retrieve_cited, write_action)
            config = {"configurable": {"thread_id": "triage-test-documents"}}
            result = await graph.ainvoke(
                {
                    "claim_id": claim["claim_id"],
                    "thread_id": "triage-test-documents",
                    "started_at": time.perf_counter(),
                },
                config,
            )

            assert result["result"]["decision"] == "NEEDS_INFO"
            snapshot = await graph.aget_state(config)
            assert snapshot.next == ("document_action_gate",)
            assert "request_documents" in snapshot.tasks[0].interrupts[0].value["actions"]

            resumed = await graph.ainvoke(Command(resume={"action": "request_documents"}), config)
            assert resumed["action_outcome"]["action"] == "request_documents"

    asyncio.run(exercise())


def test_langgraph_routes_fraud_flags_to_siu_review(tmp_path):
    async def exercise() -> None:
        claim = _claim(["repair_estimate", "driving_licence", "registration_certificate"])
        claim["incident_date"] = "2026-09-03"
        claim["reported_date"] = "2026-11-10"
        history = [{"date": date} for date in ("2026-08-28", "2026-08-01", "2026-07-01")]

        def load_claim(_claim_id: str):
            return claim, _policy(), history

        async def retrieve_clauses(_claim: dict):
            return []

        async def retrieve_cited(ids: list[str], _product: str):
            return []

        async def write_action(_state: dict, action: str):
            return {"action": action, "status": "recorded"}

        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "graph.sqlite3")) as saver:
            graph = await build_claimsense_graph(saver, load_claim, retrieve_clauses, retrieve_cited, write_action)
            config = {"configurable": {"thread_id": "triage-test-siu"}}
            result = await graph.ainvoke({
                "claim_id": claim["claim_id"],
                "thread_id": "triage-test-siu",
                "started_at": time.perf_counter(),
            }, config)

            assert result["result"]["decision"] == "REFER_SIU"
            snapshot = await graph.aget_state(config)
            assert snapshot.next == ("siu_action_gate",)
            assert snapshot.tasks[0].interrupts[0].value["actions"] == ["refer_siu", "reject"]

            resumed = await graph.ainvoke(Command(resume={"action": "refer_siu"}), config)
            assert resumed["action_outcome"]["action"] == "refer_siu"

    asyncio.run(exercise())
