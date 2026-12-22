from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Decision = Literal["COVERED", "NOT_COVERED", "NEEDS_INFO", "REFER_SIU"]

class ClaimSummary(BaseModel):
    claim_id: str
    policy_number: str
    customer_id: str
    product: str
    claim_type: str
    incident_date: str
    reported_date: str
    status: str
    claimed_amount: int | None = None
    human_intervention: str = "Review required"
    workflow_frozen: bool = False

class ClaimDetail(ClaimSummary):
    claimant_statement: str
    documents_received: list[str]
    vehicle: dict[str, object] | None = None
    estimate: dict[str, object] | None = None
    items: list[dict[str, object]] | None = None
    trip: dict[str, object] | None = None

class ClauseHit(BaseModel):
    clause_id: str
    title: str
    product: str
    text: str
    score: float = 0.0
    rrf_score: float = 0.0
    rerank_score: float = 0.0

class GuardResult(BaseModel):
    allowed: bool = True
    text: str
    codes: list[str] = Field(default_factory=list)
    pii_redacted: bool = False
    injection_flagged: bool = False
    redacted_statement: str

class PayoutBreakdown(BaseModel):
    vehicle_age_years: float | None = None
    parts_estimate: int | None = None
    depreciation_rate: float | None = None
    depreciated_parts: int | None = None
    labour: int | None = None
    idv_cap: int | None = None
    deductible: int
    final_settlement: int

class TriageResult(BaseModel):
    claim_id: str
    decision: Decision
    payout_amount: int
    payout_breakdown: PayoutBreakdown
    cited_clauses: list[str] = Field(default_factory=list)
    primary_clause: str
    missing_documents: list[str] = Field(default_factory=list)
    fraud_indicators: list[str] = Field(default_factory=list)
    rationale: str
    status: str
    stop_reason: str
    thread_id: str
    tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0

class ApprovalIn(BaseModel):
    approve: bool
    reviewer: str
    note: str = ""
    payout_override: int | None = None

class PolicyChatIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    product: str | None = None
    claim_id: str | None = None

class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)

class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, str]

class ClaimAssistantPolicy(BaseModel):
    inception_date: str | None = None
    expiry_date: str | None = None
    sum_insured: int | None = None
    deductible: int | None = None
    currency: str = "INR"

class ClaimAssistantAssessment(BaseModel):
    decision: str
    payout_amount: int
    missing_documents: list[str] = Field(default_factory=list)
    fraud_indicators: list[str] = Field(default_factory=list)

class ClaimAssistantDetails(BaseModel):
    claim_id: str
    policy_number: str
    product: str
    claim_type: str
    status: str
    incident_date: str
    reported_date: str
    claimed_amount: int | None = None
    documents_received: list[str] = Field(default_factory=list)
    claimant_statement: str
    vehicle: dict[str, str | float] | None = None
    estimate: dict[str, int | float] | None = None
    policy: ClaimAssistantPolicy
    provisional_assessment: ClaimAssistantAssessment

class PolicyChatOut(BaseModel):
    answer: str
    citations: list[str] = Field(default_factory=list)
    sources: list[ClauseHit] = Field(default_factory=list)
    claim: ClaimAssistantDetails | None = None
    answer_source: Literal["llm", "retrieval", "claim_data", "no_match"]
    model_used: str | None = None
    model_fallback_reason: str | None = None
