# Evaluation Reports

Generate the executable fixtures with `uv run python eval/build_golden_set.py`, then run `uv run python eval/harness.py --mode baseline` and `--mode improved`. Reports record a golden-set SHA-256 so the two modes can be checked against the same cases.

The baseline is a naive always-COVERED comparator, not a previous software release. Results are synthetic test evidence only. Do not describe the reported local policy-engine timing as end-to-end service latency.
