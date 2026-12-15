.PHONY: check dev hooks

# DeepEval loads .env and sends telemetry when imported, unless told not to
DEEPEVAL = DEEPEVAL_DISABLE_DOTENV=1 DEEPEVAL_TELEMETRY_OPT_OUT=1

# Every check, with no network and no .env. Synth skips building the app's zip.
check:
	uv run --no-env-file ruff check .
	uv run --no-env-file ruff format --check .
	uv run --no-env-file ty check
	$(DEEPEVAL) uv run --no-env-file pytest --cov --cov-report=term-missing
	cd dashboard && npm ci && npm run lint && npm run format:check && npm run typecheck && npm test
	cd infra && npm ci && env -i PATH="$$PATH" HOME="$$HOME" AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null npx cdk synth --strict --quiet -c env=dev -c bundle=skip

# Handler actions must come from Vite's origin, or from the app's own when it serves the build
ORIGINS = http://localhost:5173,http://localhost:8000

# The app, the dashboard's dev server and the worker, each with .env and, when it's there, Omni's .env.omni
ENV_FILES = $(foreach file,.env .env.omni,$(if $(wildcard $(file)),--env-file $(file)))

dev:
	trap 'kill 0' EXIT; \
	APP_ORIGINS=$(ORIGINS) uv run $(ENV_FILES) uvicorn backend.main:app --port 8000 --reload & \
	(cd dashboard && npm run dev) & \
	AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain \
	uv run $(ENV_FILES) opentelemetry-instrument insureco worker & \
	wait

hooks:
	git config core.hooksPath .githooks
