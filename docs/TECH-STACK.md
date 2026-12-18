# Tech stack

What Phase 2 is built with, and where each part runs. The app and the agent's tools run on AWS; the agent worker, which decides claims, runs on the laptop. Everything also runs on a laptop with no AWS at all, on SQLite.

## Language and tooling

- Python 3.12 with uv. One project with dependency groups, so each deployed zip carries only what it needs: `server` (the app), `context` (the context Lambda), `memory` (the memory Lambda), `infra` (CDK) and `dev` (the checks). The worker uses the project's own dependencies.
- ruff for lint and format, ty for types, pytest with at least 80% coverage. `make check` runs them all, with no `.env` and no network calls beyond `npm ci`'s install.
- Secrets for local work live in `.env`, never committed. Deployed, they live in Secrets Manager.

## The app: `src/backend/`

- FastAPI, with SQLAlchemy Core and psycopg. It is the system of record: claims, policies, customers, Decisions, Payments, runs, attempts and steps.
- **Locally:** uvicorn on port 8000, on a SQLite file in `.local/` unless `DATABASE_URL` is set. As a long-lived process it keeps SQLAlchemy's pool of at most 4 connections and waits up to two minutes for one.
- **Deployed:** one arm64 Lambda (python3.12) wrapped by Mangum, behind a public Function URL that the app's own guards protect (ADR 0008). It uses `NullPool`, so there is no pool and no RDS Proxy. It reads its database URL and the two agent keys from Secrets Manager on a copy's first request.
- **Database:** Aurora PostgreSQL Serverless v2 at 0–2 ACU, pausing after 5 minutes idle, public over TLS with `verify-full` (ADR 0009). The app connects as the `insureco_app` role, in schema `app`.
- Handler sign-in with Argon2id passwords and a session cookie. The agent identifies itself with an agent key in `X-API-Key`.

## The handler pages: `dashboard/`

- React, Vite and TypeScript, checked by ESLint, Prettier, `tsc` and vitest with at least 80% coverage.
- The app serves the build from `dashboard/dist` at `/`, on the same origin as `/api`. In development Vite serves them on port 5173 and proxies `/api` to the app.

## The agent worker: `src/agent/`

- LangChain 1.x and LangGraph. Each claim is a graph of its own: the security check, then the claim agent's model with its tools, then the Payment, then a save to memory, then the claim agent's reply, built from the Decision. A dispatcher graph works a run's claims up to N at once.
- The models come through OpenRouter (`OPENROUTER_API_KEY`). The security check's model is `SECURITY_CHECK_MODEL`, by default the claim agent's.
- It reaches the app with one HTTP client at `CLAIMS_AGENT_API` (or `http://localhost:8000`), sending `CLAIMS_AGENT_API_KEY` on every request.
- **Checkpoints and memory:** with `AGENT_DATABASE_URL` set, `PostgresSaver` and `PostgresStore` with pgvector on Aurora, as the `insureco_agent` role in schema `agent`, on a psycopg pool of 0–4 connections. Unset, `SqliteSaver` and `SqliteStore` with `sqlite-vec` in `.local/`. langchain-aws has no Postgres saver or store.
- Memory embeds with OpenAI's `text-embedding-3-small` at 1536 dimensions (`OPENAI_API_KEY`).

## The two routes

The claim agent's tool calls, its Payments, the security check's read of the claim and a security referral's Decision reach the app, the context layer and memory on one of two routes, fixed for each worker when it starts:

- **Direct**, with `GATEWAY_URL` unset: the app over HTTP with the direct agent key, and the context layer and memory in-process.
- **Through the Gateway**, with `GATEWAY_URL` set: an Amazon Bedrock AgentCore Gateway, reached over MCP (streamable HTTP) with `langchain-mcp-adapters`. Each attempt gets its own Cognito client-credentials token carrying its claim and customer (ADR 0002), and sends its own policy session ID in `x-amzn-bedrock-agentcore-policy-session-id` on every request, which only groups its calls (ADR 0011). The Gateway's three targets are all Lambdas:
  - `app`, which sends the app's six operations on to its Function URL with the gateway agent key (ADR 0011);
  - `context`, over the seven context-layer lookups;
  - `memory`, which searches memory on Aurora as the read-only `insureco_memory` role (ADR 0001).

  Its Policy engine runs one placeholder policy in LOG_ONLY mode.

The worker's own records stay direct on both routes: starting and failing attempts, steps, model calls, `runs/next`, `finish` and `stop`, the harness's own read of the claim, and the memory save.

## Infrastructure: `infra/`

- CDK in Python (ADR 0010), deployed from the laptop with the `AIOps` SSO profile in us-east-1. Its Lambda zips are built locally with npm and uv, with no Docker.
- Three stacks: `insureco-account` (Transaction Search and a budget), `insureco-dev-data` (Aurora and the role secrets) and `insureco-dev-app` (the app, Cognito, the three Lambda targets and the Gateway).
- Every stack, secret and output name is written once, in `src/insureco/names.py`.

## Traces

- The worker is instrumented with ADOT (`aws-opentelemetry-distro`), which gives the tracer provider and the exporter. OpenInference (`openinference-instrumentation-langchain`) traces LangChain and LangGraph on that provider, in the format AgentCore Evaluations reads. ADOT's loader finds it by its entry point, and the worker's start command turns off ADOT's own LangChain instrumentor with `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain`. Our own spans cover the security check, lookups, memory, refusals and held Payments, and each model call's span carries its cost. The worker exports only when it runs under `opentelemetry-instrument`, as `make dev` starts it, to CloudWatch Omni running locally, with Omni's settings in `.env.omni`.
- The claim graph's span is named `claim_agent`, and OpenInference marks it as an `AGENT`. Its output ends with the claim agent's reply, which the graph's last node builds from the Decision, for an evaluator to read as the agent's response. OpenInference also marks the graph's `agent` node and `after_agent` router as `AGENT` spans, inside `claim_agent`'s.
- Each Gateway request carries the claim's `traceparent`, so the Gateway's spans, its Policy decisions and the app's X-Ray trace join the claim's trace in CloudWatch, with Transaction Search on.
- The steps a handler sees, and each attempt's tokens and cost, are app records (ADR 0007), not traces.

## Phase 3

The agent orchestration moves to AgentCore Runtime, and traces move to CloudWatch and Omni in the cloud.
