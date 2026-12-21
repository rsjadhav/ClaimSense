PYTHON=.venv/Scripts/python.exe

.PHONY: data test lint
data:
	$(PYTHON) scripts/generate_claims_data.py --seed 42 --claims 60 --out data
 test:
	uv run pytest -q
lint:
	uv run ruff check .
