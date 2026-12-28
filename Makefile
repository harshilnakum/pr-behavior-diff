.PHONY: install lint format test check eval-rules eval-model compare

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

test:
	uv run pytest

check: lint test

eval-rules:
	uv run python -m evals.runner --mode rules --json evals/results/rules.json --md evals/results/rules.md

eval-model:
	uv run python -m evals.runner --mode model --json evals/results/model.json --md evals/results/model.md

compare:
	uv run python -m evals.compare --md evals/results/compare.md
