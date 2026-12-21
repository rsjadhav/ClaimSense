from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from .contracts import TriageResult


class AgentState(TypedDict, total=False):
    claim_id: str
    claim: dict[str, Any]
    policy: dict[str, Any]
    history: list[dict[str, Any]]
    result: TriageResult
    approval: dict[str, Any] | None
    steps: int


async def build_claimsense_graph(checkpoint_db: str):
    graph = StateGraph(AgentState)

    async def load_claim(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def screen_input(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def fraud_check(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def retrieve_clauses(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def assess(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def settle(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def validate_output(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    async def approval_gate(state: AgentState) -> AgentState:
        approval = interrupt({"thread_id": state["claim_id"], "action": "approve_edit_reject"})
        return {**state, "approval": approval, "steps": state.get("steps", 0) + 1}

    async def act(state: AgentState) -> AgentState:
        return {**state, "steps": state.get("steps", 0) + 1}

    graph.add_node("load_claim", load_claim)
    graph.add_node("screen_input", screen_input)
    graph.add_node("fraud_check", fraud_check)
    graph.add_node("retrieve_clauses", retrieve_clauses)
    graph.add_node("assess", assess)
    graph.add_node("settle", settle)
    graph.add_node("validate_output", validate_output)
    graph.add_node("approval_gate", approval_gate)
    graph.add_node("act", act)

    graph.set_entry_point("load_claim")
    graph.add_edge("load_claim", "screen_input")
    graph.add_edge("screen_input", "fraud_check")
    graph.add_edge("fraud_check", "retrieve_clauses")
    graph.add_edge("retrieve_clauses", "assess")
    graph.add_edge("assess", "settle")
    graph.add_edge("settle", "validate_output")
    graph.add_edge("validate_output", "approval_gate")
    graph.add_edge("approval_gate", "act")
    graph.add_edge("act", END)

    checkpointer = AsyncSqliteSaver.from_conn_string(checkpoint_db)
    return graph.compile(checkpointer=checkpointer)
