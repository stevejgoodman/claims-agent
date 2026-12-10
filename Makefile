.PHONY: check dev hooks

# DeepEval loads .env and sends telemetry when imported, unless told not to
DEEPEVAL = DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1

# Every check, with no network and no .env
check:
	uv run --no-env-file ruff check .
	uv run --no-env-file ruff format --check .
	uv run --no-env-file ty check
	$(DEEPEVAL) uv run --no-env-file pytest --cov --cov-report=term-missing
	cd dashboard && npm ci && npm run lint && npm run format:check && npm run typecheck && npm test

# Handler actions must come from Vite's origin, or from the app's own when it serves the build
ORIGINS = http://localhost:5173,http://localhost:8000

dev:
	trap 'kill 0' EXIT; \
	APP_ORIGINS=$(ORIGINS) uv run uvicorn backend.main:app --port 8000 --reload & \
	(cd dashboard && npm run dev) & \
	wait

hooks:
	git config core.hooksPath .githooks
