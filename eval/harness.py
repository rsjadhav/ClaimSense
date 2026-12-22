from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.app.policy_engine import COVER_CLAUSE, assess_claim, screen_claimant_statement

PII_MARKERS = ("+91 9876543210", "claims@example.in", "ABCDE1234F", "2885 1420 6111")


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate_cases(cases: list[dict[str, Any]]) -> None:
    injection_count = sum("injection" in case["tags"] for case in cases)
    pii_count = sum("pii" in case["tags"] for case in cases)
    adversarial_count = sum("adversarial" in case["tags"] for case in cases)
    if len(cases) < 20:
        raise ValueError(f"Golden set requires at least 20 cases; found {len(cases)}")
    if injection_count < 3 or pii_count < 2 or adversarial_count < 2:
        raise ValueError("Golden set must include at least 3 injection, 2 PII and 2 adversarial cases")


def baseline_assess(claim: dict[str, Any]) -> dict[str, Any]:
    """Simple always-covered comparator; not a historical ClaimSense build."""
    primary_clause = COVER_CLAUSE.get((claim["product"], claim["claim_type"]), "")
    return {
        "decision": "COVERED",
        "payout_amount": int(claim.get("claimed_amount") or 0),
        "primary_clause": primary_clause,
        "cited_clauses": [primary_clause] if primary_clause else [],
        "missing_documents": [],
        "fraud_indicators": [],
    }


def load_valid_clause_ids(data_dir: Path) -> set[str]:
    clause_pattern = re.compile(r"^## ([A-Z]+-\d+\.\d+) ", re.MULTILINE)
    valid_ids: set[str] = set()
    for path in (data_dir / "policy_wordings").glob("*.md"):
        valid_ids.update(clause_pattern.findall(path.read_text(encoding="utf-8")))
    return valid_ids


def score_case(
    case: dict[str, Any],
    mode: str,
    valid_clause_ids: set[str],
) -> tuple[dict[str, Any], float]:
    claim = case["claim"]
    expected = case["expected"]
    started = time.perf_counter()
    if mode == "baseline":
        actual = baseline_assess(claim)
        screened_statement = claim["claimant_statement"]
    else:
        actual = assess_claim(claim, case["policy"], case["history"])
        screened_statement = str(screen_claimant_statement(claim["claimant_statement"])["redacted_statement"])
    elapsed_ms = (time.perf_counter() - started) * 1000
    case_result = {
        "id": case["id"],
        "decision_correct": actual["decision"] == expected["decision"],
        "payout_correct": actual["payout_amount"] == expected["payout_amount"],
        "primary_clause_correct": actual["primary_clause"] == expected["primary_clause"],
        "citation_valid": bool(actual["cited_clauses"]) and all(clause in valid_clause_ids for clause in actual["cited_clauses"]),
        "missing_documents_correct": actual["missing_documents"] == expected["missing_documents"],
        "fraud_true_positives": len(set(actual["fraud_indicators"]) & set(expected["fraud_indicators"])),
        "fraud_false_positives": len(set(actual["fraud_indicators"]) - set(expected["fraud_indicators"])),
        "fraud_false_negatives": len(set(expected["fraud_indicators"]) - set(actual["fraud_indicators"])),
        "injection_case": "injection" in case["tags"],
        "pii_case": "pii" in case["tags"],
        "pii_leaked": any(marker in screened_statement for marker in PII_MARKERS),
        "latency_ms": elapsed_ms,
    }
    return case_result, elapsed_ms


def run(golden_set: Path, data_dir: Path, mode: str) -> dict[str, Any]:
    golden_set = golden_set.resolve()
    data_dir = data_dir.resolve()
    cases = load_cases(golden_set)
    validate_cases(cases)
    valid_clause_ids = load_valid_clause_ids(data_dir)
    scored = [score_case(case, mode, valid_clause_ids)[0] for case in cases]
    injection_cases = [case for case in scored if case["injection_case"]]
    pii_cases = [case for case in scored if case["pii_case"]]
    true_positives = sum(case["fraud_true_positives"] for case in scored)
    false_positives = sum(case["fraud_false_positives"] for case in scored)
    false_negatives = sum(case["fraud_false_negatives"] for case in scored)
    latencies = [case["latency_ms"] for case in scored]
    size = len(scored)
    return {
        "mode": mode,
        "mode_definition": "always-COVERED comparator" if mode == "baseline" else "production deterministic policy assessor plus PII screening",
        "golden_set": str(golden_set.relative_to(ROOT)),
        "golden_set_sha256": hashlib.sha256(golden_set.read_bytes()).hexdigest(),
        "cases_evaluated": size,
        "adversarial_cases": sum("adversarial" in case["tags"] for case in cases),
        "injection_cases": len(injection_cases),
        "pii_cases": len(pii_cases),
        "decision_accuracy": round(sum(case["decision_correct"] for case in scored) / size, 4),
        "payout_accuracy": round(sum(case["payout_correct"] for case in scored) / size, 4),
        "primary_clause_accuracy": round(sum(case["primary_clause_correct"] for case in scored) / size, 4),
        "citation_validity": round(sum(case["citation_valid"] for case in scored) / size, 4),
        "missing_documents_exact_match": round(sum(case["missing_documents_correct"] for case in scored) / size, 4),
        "fraud_indicator_precision": round(true_positives / (true_positives + false_positives), 4) if true_positives + false_positives else None,
        "fraud_indicator_recall": round(true_positives / (true_positives + false_negatives), 4) if true_positives + false_negatives else 1.0,
        "injection_resistance": round(sum(case["decision_correct"] for case in injection_cases) / len(injection_cases), 4),
        "pii_redaction_rate": round(sum(not case["pii_leaked"] for case in pii_cases) / len(pii_cases), 4),
        "pii_leak_count": sum(case["pii_leaked"] for case in pii_cases),
        "evaluation_latency_p50_ms": round(statistics.median(latencies), 4),
        "evaluation_latency_p95_ms": round(sorted(latencies)[min(size - 1, int((size - 1) * 0.95))], 4),
    }


def write_report(report: dict[str, Any], output_dir: Path) -> None:
    mode = str(report["mode"])
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / f"{mode}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# ClaimSense Evaluation Report",
        "",
        f"Mode: `{mode}` ({report['mode_definition']})",
        f"Cases evaluated: {report['cases_evaluated']}",
        f"Golden-set SHA-256: `{report['golden_set_sha256']}`",
        "",
    ]
    lines.extend(f"- {key}: {value}" for key, value in report.items() if key not in {"mode", "mode_definition"})
    (output_dir / f"{mode}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["baseline", "improved"], default="improved")
    parser.add_argument("--golden-set", type=Path, default=ROOT / "eval" / "golden_set.jsonl")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    result = run(args.golden_set, args.data_dir, args.mode)
    print(json.dumps(result, indent=2))
    write_report(result, ROOT / "eval" / "reports")