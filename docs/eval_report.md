# Evaluation Report

Build the executable golden fixtures, then record baseline and improved modes against the identical set:

```powershell
uv run python eval/build_golden_set.py
uv run python eval/harness.py --mode baseline
uv run python eval/harness.py --mode improved
uv run pytest -q tests/test_eval_harness.py
```

The checked-in reports use 25 synthetic cases and include the SHA-256 of the exact JSONL set. Baseline is a deliberately naive always-COVERED comparator, not a previous ClaimSense release. In the recorded run, decision accuracy was 52% baseline versus 100% production assessor; payout accuracy 8% versus 100%; injection-case accuracy 66.67% versus 100%; PII redaction 0% versus 100%. The production assessor also reached 100% clause, citation-validity, missing-document and fraud-indicator scores on these fixtures.

These are deterministic fixture results, not estimates of real-world claim accuracy. The tiny evaluation latency measures only local policy-engine execution and must not be presented as end-to-end API latency. Do not load `ground_truth.jsonl` from runtime API or MCP code.
