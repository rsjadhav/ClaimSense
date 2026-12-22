from pathlib import Path

from eval.harness import load_cases, run, validate_cases

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_SET = ROOT / "eval" / "golden_set.jsonl"


def test_golden_set_meets_case_and_adversarial_coverage():
    cases = load_cases(GOLDEN_SET)

    validate_cases(cases)

    assert len(cases) == 25
    assert sum("injection" in case["tags"] for case in cases) == 3
    assert sum("pii" in case["tags"] for case in cases) == 2
    assert sum("adversarial" in case["tags"] for case in cases) == 2


def test_production_assessor_improves_on_naive_baseline():
    baseline = run(GOLDEN_SET, ROOT / "data", "baseline")
    improved = run(GOLDEN_SET, ROOT / "data", "improved")

    assert baseline["golden_set_sha256"] == improved["golden_set_sha256"]
    assert improved["decision_accuracy"] > baseline["decision_accuracy"]
    assert improved["payout_accuracy"] > baseline["payout_accuracy"]
    assert improved["injection_resistance"] > baseline["injection_resistance"]
    assert improved["pii_redaction_rate"] > baseline["pii_redaction_rate"]