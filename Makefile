.PHONY: check fast fmt

# The gate: everything must pass before a change lands.
check:
	uv lock --check
	uv run ruff format --check runtime gpai tests migrations
	uv run ruff check runtime gpai tests
	uv run mypy runtime gpai tests
	uv run vulture
	uv run pytest

# While working: lint, types and the tests you name (make fast T=tests/test_tasks.py).
fast:
	uv run ruff check runtime gpai tests
	uv run mypy runtime gpai tests
	uv run pytest $(T)

fmt:
	uv run ruff format runtime gpai tests migrations
	uv run ruff check --fix runtime gpai tests
