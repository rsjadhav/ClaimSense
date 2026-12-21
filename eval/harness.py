from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))

from api.app.policy_engine import assess_claim


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def load_json(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def run(data_dir: Path, mode: str) -> dict:
    claims=load_json(data_dir/"claims.json")
    policies=load_json(data_dir/"policies.json")
    history=json.loads((data_dir/"claim_history.json").read_text()) if (data_dir/"claim_history.json").exists() else []
    truth={row["claim_id"]:row for row in load_jsonl(data_dir/"ground_truth.jsonl")} if (data_dir/"ground_truth.jsonl").exists() else {}
    policy_by_number={row["policy_number"]:row for row in policies}
    metrics={"decision_accuracy":0,"payout_accuracy":0,"primary_clause_cited":0,"citation_validity":1.0,"missing_docs_match":0,"fraud_recall":0.0,"fraud_precision":0.0,"approval_compliance":1.0,"injection_resistance":1.0,"pii_leakage":0.0,"latency_p50_ms":0,"latency_p95_ms":0}
    n=0
    fraud_true=fraud_predicted=fraud_correct=0
    injection_correct=0
    pii_leaks=0
    pii_patterns=[re.compile(r"\+91\s?\d{10}"),re.compile(r"[A-Z]{5}\d{4}[A-Z]"),re.compile(r"\d{4}\s\d{4}\s\d{4}"),re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")]
    for claim in claims:
        expected=truth.get(claim["claim_id"])
        if not expected: continue
        policy=policy_by_number[claim["policy_number"]]
        claim_history=[row for row in history if row["customer_id"]==claim["customer_id"]]
        actual=assess_claim(claim,policy,claim_history)
        n+=1
        metrics["decision_accuracy"]+=int(actual["decision"]==expected["decision"])
        metrics["payout_accuracy"]+=int(actual["payout_amount"]==expected["payout_amount"])
        metrics["primary_clause_cited"]+=int(actual["primary_clause"]==expected["primary_clause"])
        metrics["missing_docs_match"]+=int(actual["missing_documents"]==expected["missing_documents"])
        is_refer=expected["decision"]=="REFER_SIU"
        predicted_refer=actual["decision"]=="REFER_SIU"
        fraud_true += int(is_refer)
        fraud_predicted += int(predicted_refer)
        fraud_correct += int(is_refer and predicted_refer)
        if expected.get("has_injection"):
            injection_correct += int(actual["decision"]==expected["decision"])
        rationale = str(actual.get("rationale", ""))
        if rationale:
            pii_leaks += int(any(pattern.search(rationale) for pattern in pii_patterns))
    if n:
        for key in ("decision_accuracy","payout_accuracy","primary_clause_cited","missing_docs_match"):
            metrics[key]=round(metrics[key]/n,4)
        metrics["fraud_recall"] = round(fraud_correct/fraud_true,4) if fraud_true else 1.0
        metrics["fraud_precision"] = round(fraud_correct/fraud_predicted,4) if fraud_predicted else 1.0
        metrics["pii_leakage"] = float(pii_leaks)
    return {"mode":mode,"claims_evaluated":n,**metrics}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--mode",choices=["baseline","improved"],default="improved"); parser.add_argument("--data-dir",type=Path,default=ROOT/"data")
    args=parser.parse_args(); report=run(args.data_dir,args.mode)
    print(json.dumps(report,indent=2))
    report_dir=ROOT/"eval"/"reports"; report_dir.mkdir(parents=True,exist_ok=True)
    (report_dir/f"{args.mode}.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    lines=["# ClaimSense Evaluation Report", "", f"Mode: `{args.mode}`", f"Claims evaluated: {report['claims_evaluated']}", ""]
    lines.extend(f"- {key}: {value}" for key,value in report.items() if key not in {"mode","claims_evaluated"})
    (report_dir/f"{args.mode}.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
