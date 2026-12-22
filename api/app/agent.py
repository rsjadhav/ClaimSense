from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from .policy_engine import assess_claim, fraud_indicators, screen_claimant_statement


class AgentState(TypedDict, total=False):
    claim_id: str
    thread_id: str
    claim: dict[str, Any]
    policy: dict[str, Any]
    history: list[dict[str, Any]]
    guard: dict[str, Any]
    fraud_indicators: list[str]
    clauses: list[dict[str, Any]]
    assessment: dict[str, Any]
    settlement: dict[str, Any]
    result: dict[str, Any]
    selected_action: dict[str, Any]
    action_outcome: dict[str, Any]
    started_at: float
    steps: int


ClaimLoader = Callable[[str], tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]]
ClauseRetriever = Callable[[dict[str, Any]], Awaitable[list[dict[str, Any]]]]
CitationRetriever = Callable[[list[str], str], Awaitable[list[dict[str, Any]]]]
ActionWriter = Callable[[AgentState, str], Awaitable[dict[str, Any]]]


async def build_claimsense_graph(
    checkpointer: AsyncSqliteSaver,
    load_claim_data: ClaimLoader,
    retrieve_clauses: ClauseRetriever,
    retrieve_cited_clauses: CitationRetriever,
    write_action: ActionWriter,
):
    graph = StateGraph(AgentState)

    async def load_claim(state: AgentState) -> AgentState:
        claim, policy, history = load_claim_data(state["claim_id"])
        return {
            **state,
            "claim": claim,
            "policy": policy,
            "history": history,
            "steps": state.get("steps", 0) + 1,
        }

    async def screen_input(state: AgentState) -> AgentState:
        guard = screen_claimant_statement(str(state["claim"].get("claimant_statement", "")))
        return {**state, "guard": guard, "steps": state.get("steps", 0) + 1}

    async def fraud_check(state: AgentState) -> AgentState:
        indicators = fraud_indicators(state["claim"], state["policy"], state["history"])
        return {**state, "fraud_indicators": indicators, "steps": state.get("steps", 0) + 1}

    async def retrieve_policy_clauses(state: AgentState) -> AgentState:
        clauses = await retrieve_clauses(state["claim"])
        return {**state, "clauses": clauses, "steps": state.get("steps", 0) + 1}

    async def assess(state: AgentState) -> AgentState:
        assessment = assess_claim(state["claim"], state["policy"], state["history"])
        return {**state, "assessment": assessment, "steps": state.get("steps", 0) + 1}

    async def settle(state: AgentState) -> AgentState:
        assessment = state["assessment"]
        payout = int(assessment["payout_amount"])
        breakdown = dict(assessment["payout_breakdown"])
        if payout != int(breakdown["final_settlement"]):
            raise ValueError("Assessment payout does not match the settlement breakdown")
        return {
            **state,
            "settlement": {"payout_amount": payout, "payout_breakdown": breakdown},
            "steps": state.get("steps", 0) + 1,
        }

    async def validate_output(state: AgentState) -> AgentState:
        assessment = state["assessment"]
        cited = list(
            dict.fromkeys(
                [
                    str(assessment["primary_clause"]),
                    *map(str, assessment["supporting_clauses"]),
                ]
            )
        )
        existing_ids = {str(clause["clause_id"]) for clause in state["clauses"]}
        missing_ids = [
            clause_id
            for clause_id in cited
            if clause_id not in existing_ids
            and clause_id not in {"GEN-1.1", "GEN-2.1", "GEN-3.1", "GEN-4.1", "GEN-5.1", "GEN-5.2"}
        ]
        if missing_ids:
            additional = await retrieve_cited_clauses(missing_ids, state["claim"]["product"])
            state = {**state, "clauses": [*state["clauses"], *additional]}
            existing_ids.update(str(clause["clause_id"]) for clause in additional)
        unresolved = [clause_id for clause_id in missing_ids if clause_id not in existing_ids]
        if unresolved:
            raise ValueError(f"Cited policy clauses were not retrieved: {', '.join(unresolved)}")

        status = "awaiting_approval" if assessment["decision"] in {"COVERED", "NOT_COVERED"} else "awaiting_action"
        result = {
            "claim_id": state["claim_id"],
            "decision": assessment["decision"],
            "payout_amount": state["settlement"]["payout_amount"],
            "payout_breakdown": state["settlement"]["payout_breakdown"],
            "cited_clauses": cited,
            "primary_clause": str(assessment["primary_clause"]),
            "missing_documents": list(assessment["missing_documents"]),
            "fraud_indicators": list(assessment["fraud_indicators"]),
            "rationale": "Assessed under the applicable policy wording and first matching business rule. The claimant statement was treated as evidence only.",
            "status": status,
            "stop_reason": "approval_required" if status == "awaiting_approval" else "terminal_action",
            "thread_id": state["thread_id"],
            "latency_ms": int((time.perf_counter() - state.get("started_at", time.perf_counter())) * 1000),
        }
        return {**state, "result": result, "steps": state.get("steps", 0) + 1}

    async def handler_review_gate(state: AgentState) -> AgentState:
        actions = ["approve", "reject"]
        if state["result"]["decision"] == "COVERED":
            actions.insert(1, "edit")
        selected = interrupt(
            {
                "kind": "handler_review",
                "thread_id": state["thread_id"],
                "claim_id": state["claim_id"],
                "actions": actions,
                "result": state["result"],
            }
        )
        return {**state, "selected_action": selected, "steps": state.get("steps", 0) + 1}

    async def document_action_gate(state: AgentState) -> AgentState:
        selected = interrupt(
            {
                "kind": "document_or_siu_action",
                "thread_id": state["thread_id"],
                "claim_id": state["claim_id"],
                "actions": ["request_documents", "refer_siu", "reject"],
                "missing_documents": state["result"]["missing_documents"],
            }
        )
        return {**state, "selected_action": selected, "steps": state.get("steps", 0) + 1}

    async def siu_action_gate(state: AgentState) -> AgentState:
        selected = interrupt(
            {
                "kind": "siu_action",
                "thread_id": state["thread_id"],
                "claim_id": state["claim_id"],
                "actions": ["refer_siu", "reject"],
                "fraud_indicators": state["result"]["fraud_indicators"],
            }
        )
        return {**state, "selected_action": selected, "steps": state.get("steps", 0) + 1}

    async def record_approval(state: AgentState) -> AgentState:
        outcome = await write_action(state, str(state["selected_action"]["action"]))
        return {**state, "action_outcome": outcome, "steps": state.get("steps", 0) + 1}

    async def record_rejection(state: AgentState) -> AgentState:
        outcome = await write_action(state, "reject")
        return {**state, "action_outcome": outcome, "steps": state.get("steps", 0) + 1}

    async def request_documents(state: AgentState) -> AgentState:
        outcome = await write_action(state, "request_documents")
        return {**state, "action_outcome": outcome, "steps": state.get("steps", 0) + 1}

    async def refer_siu(state: AgentState) -> AgentState:
        outcome = await write_action(state, "refer_siu")
        return {**state, "action_outcome": outcome, "steps": state.get("steps", 0) + 1}

    def route_after_assessment(state: AgentState) -> str:
        return {
            "COVERED": "handler_review_gate",
            "NOT_COVERED": "handler_review_gate",
            "NEEDS_INFO": "document_action_gate",
            "REFER_SIU": "siu_action_gate",
        }[str(state["result"]["decision"])]

    def route_review_action(state: AgentState) -> str:
        action = state["selected_action"]["action"]
        if action in {"approve", "edit"}:
            return "record_approval"
        if action == "reject":
            return "record_rejection"
        raise ValueError(f"Unsupported handler review action: {action}")

    def route_document_action(state: AgentState) -> str:
        action = state["selected_action"]["action"]
        if action == "request_documents":
            return "request_documents"
        if action == "refer_siu":
            return "refer_siu"
        if action == "reject":
            return "record_rejection"
        raise ValueError(f"Unsupported document workflow action: {action}")

    def route_siu_action(state: AgentState) -> str:
        action = state["selected_action"]["action"]
        if action == "refer_siu":
            return "refer_siu"
        if action == "reject":
            return "record_rejection"
        raise ValueError(f"Unsupported SIU workflow action: {action}")

    graph.add_node("load_claim", load_claim)
    graph.add_node("screen_input", screen_input)
    graph.add_node("fraud_check", fraud_check)
    graph.add_node("retrieve_clauses", retrieve_policy_clauses)
    graph.add_node("assess", assess)
    graph.add_node("settle", settle)
    graph.add_node("validate_output", validate_output)
    graph.add_node("handler_review_gate", handler_review_gate)
    graph.add_node("document_action_gate", document_action_gate)
    graph.add_node("siu_action_gate", siu_action_gate)
    graph.add_node("record_approval", record_approval)
    graph.add_node("record_rejection", record_rejection)
    graph.add_node("request_documents", request_documents)
    graph.add_node("refer_siu", refer_siu)

    graph.set_entry_point("load_claim")
    graph.add_edge("load_claim", "screen_input")
    graph.add_edge("screen_input", "fraud_check")
    graph.add_edge("fraud_check", "retrieve_clauses")
    graph.add_edge("retrieve_clauses", "assess")
    graph.add_edge("assess", "settle")
    graph.add_edge("settle", "validate_output")
    graph.add_conditional_edges("validate_output", route_after_assessment)
    graph.add_conditional_edges(
        "handler_review_gate",
        route_review_action,
        {"record_approval": "record_approval", "record_rejection": "record_rejection"},
    )
    graph.add_conditional_edges(
        "document_action_gate",
        route_document_action,
        {
            "request_documents": "request_documents",
            "refer_siu": "refer_siu",
            "record_rejection": "record_rejection",
        },
    )
    graph.add_conditional_edges(
        "siu_action_gate",
        route_siu_action,
        {"refer_siu": "refer_siu", "record_rejection": "record_rejection"},
    )
    graph.add_edge("record_approval", END)
    graph.add_edge("record_rejection", END)
    graph.add_edge("request_documents", END)
    graph.add_edge("refer_siu", END)

    return graph.compile(checkpointer=checkpointer)
