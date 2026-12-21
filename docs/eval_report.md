# Evaluation Report

Run baseline and improved modes on the same seed:

```powershell
uv run python eval/harness.py --mode baseline --data-dir data
uv run python eval/harness.py --mode improved --data-dir data
```

Store reports in eval/reports/. Re-run on an unseen seed and compare decision, payout, clause and fraud metrics. Do not inspect ground_truth.jsonl from runtime API or MCP code.
