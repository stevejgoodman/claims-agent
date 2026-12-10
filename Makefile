.PHONY: check dev hooks

# DeepEval loads .env and sends telemetry when imported, unless told not to
DEEPEVAL = DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1

# Every check, with no network and no .env
check:
	uv run --no-env-file ruff check .
	uv run --no-env-file ruff format --check .
	uv run --no-env-file ty check
	$(DEEPEVAL) uv run --no-env-file pytest --cov --cov-report=term-missing

dev:
	uv run uvicorn backend.main:app --port 8000 --reload

hooks:
	git config core.hooksPath .githooks
