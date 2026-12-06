.PHONY: install test lint eval redteam demo-db

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check . && ruff format --check .

eval:
	governed-text2sql eval --backend rules --out docs/results_rules.json

redteam:
	governed-text2sql redteam --out docs/redteam_results.json

demo-db:
	governed-text2sql build-demo-db src/governed_text2sql/data/demo.db
