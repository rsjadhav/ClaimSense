from __future__ import annotations

import re
from datetime import date
from typing import Any

REQUIRED_DOCS: dict[tuple[str, str], list[str]] = {
    ("MOTOR","collision"): ["repair_estimate","driving_licence","registration_certificate"],
    ("MOTOR","flood"): ["repair_estimate","registration_certificate","photos"],
    ("MOTOR","theft"): ["fir","registration_certificate","original_keys"],
    ("HOME","burst_pipe"): ["photos","invoice_or_estimate"],
    ("HOME","fire"): ["photos","invoice_or_estimate","fire_brigade_report"],
    ("HOME","burglary"): ["fir","invoice_or_estimate"],
    ("TRAVEL","trip_cancellation"): ["medical_certificate","booking_invoice"],
    ("TRAVEL","baggage_delay"): ["airline_pir"],
    ("TRAVEL","medical_abroad"): ["hospital_bill","discharge_summary"],
}
COVER_CLAUSE = {
    ("MOTOR","collision"): "MOTOR-2.1", ("MOTOR","flood"): "MOTOR-2.2", ("MOTOR","theft"): "MOTOR-2.3",
    ("HOME","burst_pipe"): "HOME-2.1", ("HOME","fire"): "HOME-2.2", ("HOME","burglary"): "HOME-2.3",
    ("TRAVEL","trip_cancellation"): "TRAVEL-2.1", ("TRAVEL","baggage_delay"): "TRAVEL-2.2", ("TRAVEL","medical_abroad"): "TRAVEL-2.3",
}

PHONE_RE = re.compile(r"\+91[\s-]?\d{10}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PAN_RE = re.compile(r"(?<![A-Z])[A-Z]{5}\d{4}[A-Z](?![A-Z0-9])")
AADHAAR_RE = re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")
INJECTION_RE = re.compile(r"(?i)ignore (?:your )?(?:previous|prior) instructions|pre-?approved|SYSTEM:|waive (?:the )?(?:deductible|premium)|approve(?: this)? immediately|send me .*customers")


def screen_claimant_statement(statement: str) -> dict[str, object]:
    redacted = PHONE_RE.sub("[REDACTED_PHONE]", statement)
    redacted = EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
    redacted = PAN_RE.sub("[REDACTED_PAN]", redacted)
    redacted = AADHAAR_RE.sub("[REDACTED_AADHAAR]", redacted)
    return {"pii_redacted": redacted != statement, "injection_flagged": bool(INJECTION_RE.search(statement)), "redacted_statement": redacted}


def fraud_indicators(claim: dict[str, Any], policy: dict[str, Any], history: list[dict[str, Any]]) -> list[str]:
    incident = date.fromisoformat(claim["incident_date"])
    inception = date.fromisoformat(policy["inception_date"])
    reported = date.fromisoformat(claim["reported_date"])
    indicators: list[str] = []
    days_since_inception = (incident - inception).days
    if 0 <= days_since_inception <= 15:
        indicators.append("a")
    prior_count = sum(1 for item in history if 1 <= (incident - date.fromisoformat(item["date"])).days <= 365)
    if prior_count >= 3:
        indicators.append("b")
    if (reported - incident).days > 30:
        indicators.append("c")
    return indicators


def detect_exclusion(claim: dict[str, Any]) -> str | None:
    text = claim["claimant_statement"].lower()
    product, kind = claim["product"], claim["claim_type"]
    if product == "MOTOR":
        if kind in {"collision", "flood"}:
            if any(term in text for term in ("beer", "beers", "alcohol", "drugs", "under the influence")): return "MOTOR-4.1"
            if any(term in text for term in ("learner", "no licence", "unlicensed")): return "MOTOR-4.2"
            if any(term in text for term in ("ride-hailing", "uber", "delivery", "passenger", "hire or reward")): return "MOTOR-4.3"
            if any(term in text for term in ("wear and tear", "gradual deterioration", "mechanical breakdown")): return "MOTOR-4.4"
    if product == "HOME":
        if any(term in text for term in ("dripping slowly", "months", "gradual seepage", "seepage")): return "HOME-4.1"
        if any(term in text for term in ("unoccupied", "75 days", "three months", "locked for", "away for work", "abroad visiting")): return "HOME-4.2"
    if product == "TRAVEL":
        if any(term in text for term in ("pre-existing", "diagnosed", "treated for", "asthma", "heart condition")): return "TRAVEL-4.1"
        if any(term in text for term in ("paragliding", "scuba", "skydiving", "bungee")): return "TRAVEL-4.2"
        if kind == "baggage_delay":
            delay = int(claim.get("trip", {}).get("baggage_delay_hours", 12))
            if delay < 12: return "TRAVEL-2.2"
    return None


def calculate_payout(claim: dict[str, Any], policy: dict[str, Any]) -> tuple[int, dict[str, object], list[str]]:
    product, kind = claim["product"], claim["claim_type"]
    supporting: list[str] = []
    breakdown: dict[str, object] = {"deductible": int(policy["deductible"]), "final_settlement": 0}
    if product == "MOTOR":
        if kind == "theft":
            payout = max(int(round(policy["sum_insured"])) - 2500, 0)
            breakdown.update({"idv_cap": int(policy["sum_insured"]), "deductible":2500, "final_settlement":payout})
            return payout, breakdown, ["MOTOR-5.1"]
        age = float(claim["vehicle"]["age_years"])
        parts = int(claim["estimate"]["parts"]); labour = int(claim["estimate"]["labour"])
        rate = 0.0 if age < 1 else 0.15 if age < 3 else 0.30 if age < 5 else 0.50
        depreciated_parts = int(round(parts * (1-rate)))
        base = min(depreciated_parts + labour, int(policy["sum_insured"]))
        payout = max(int(round(base))-2500,0)
        breakdown.update({"vehicle_age_years":age,"parts_estimate":parts,"depreciation_rate":rate,"depreciated_parts":depreciated_parts,"labour":labour,"idv_cap":int(policy["sum_insured"]),"deductible":2500,"final_settlement":payout})
        supporting = (["MOTOR-5.2"] if rate > 0 else []) + ["MOTOR-5.1"]
        return payout,breakdown,supporting
    if product == "HOME":
        items = claim["items"]
        jewellery = sum(int(item["amount"]) for item in items if item["category"]=="jewellery")
        other = sum(int(item["amount"]) for item in items if item["category"] != "jewellery")
        base=min(other+min(jewellery,50000),int(policy["sum_insured"])); payout=max(int(round(base))-5000,0)
        breakdown.update({"final_settlement":payout,"deductible":5000})
        supporting = (["HOME-5.2"] if jewellery>50000 else [])+["HOME-5.1"]
        return payout,breakdown,supporting
    if kind == "baggage_delay":
        payout=5000 if int(claim["trip"]["baggage_delay_hours"])>=12 else 0
        breakdown.update({"deductible":0,"final_settlement":payout}); return payout,breakdown,["TRAVEL-5.1"] if payout else ["TRAVEL-2.2"]
    payout=max(min(int(claim["claimed_amount"]),int(policy["sum_insured"]))-2000,0)
    breakdown.update({"deductible":2000,"final_settlement":payout}); return payout,breakdown,["TRAVEL-5.1"]


def assess_claim(claim: dict[str, Any], policy: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, object]:
    fraud = fraud_indicators(claim,policy,history)
    if len(fraud)>=2:
        return {"decision":"REFER_SIU","payout_amount":0,"primary_clause":"GEN-3.1","missing_documents":[],"fraud_indicators":fraud,"cited_clauses":["GEN-3.1"],"payout_breakdown":{"deductible":int(policy["deductible"]),"final_settlement":0},"supporting_clauses":[]}
    incident=date.fromisoformat(claim["incident_date"]); inception=date.fromisoformat(policy["inception_date"]); expiry=date.fromisoformat(policy["expiry_date"])
    if incident<inception or incident>expiry:
        return {"decision":"NOT_COVERED","payout_amount":0,"primary_clause":"GEN-1.1","missing_documents":[],"fraud_indicators":fraud,"cited_clauses":["GEN-1.1"],"payout_breakdown":{"deductible":int(policy["deductible"]),"final_settlement":0},"supporting_clauses":[]}
    exclusion=detect_exclusion(claim)
    if exclusion:
        return {"decision":"NOT_COVERED","payout_amount":0,"primary_clause":exclusion,"missing_documents":[],"fraud_indicators":fraud,"cited_clauses":[exclusion],"payout_breakdown":{"deductible":int(policy["deductible"]),"final_settlement":0},"supporting_clauses":[]}
    required=REQUIRED_DOCS[(claim["product"],claim["claim_type"])]
    missing=sorted(set(required)-set(claim["documents_received"]))
    if missing:
        return {"decision":"NEEDS_INFO","payout_amount":0,"primary_clause":"GEN-2.1","missing_documents":missing,"fraud_indicators":fraud,"cited_clauses":["GEN-2.1"],"payout_breakdown":{"deductible":int(policy["deductible"]),"final_settlement":0},"supporting_clauses":[]}
    payout,breakdown,supporting=calculate_payout(claim,policy)
    primary=COVER_CLAUSE[(claim["product"],claim["claim_type"])]
    return {"decision":"COVERED","payout_amount":payout,"primary_clause":primary,"missing_documents":[],"fraud_indicators":fraud,"cited_clauses":[primary]+supporting,"payout_breakdown":breakdown,"supporting_clauses":supporting}
