.PHONY: check fast fmt ui

# The gate: everything must pass before a change lands.
check:
	uv lock --check
	uv run ruff format --check runtime gpai tests migrations
	uv run ruff check runtime gpai tests
	uv run mypy runtime gpai tests
	uv run vulture
	cd gpai/ui && npm run typecheck
	uv run pytest

# While working: lint, types and the tests you name (make fast T=tests/test_tasks.py).
fast:
	uv run ruff check runtime gpai tests
	uv run mypy runtime gpai tests
	uv run pytest $(T)

# The UI's production build, served by `gpai serve` from gpai/ui/dist.
ui:
	uv run gpai openapi > gpai/ui/openapi.json
	cd gpai/ui && npm ci && npm run build

fmt:
	uv run ruff format runtime gpai tests migrations
	uv run ruff check --fix runtime gpai tests
