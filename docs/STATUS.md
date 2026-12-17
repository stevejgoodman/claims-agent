# Status

## What runs where

Phase 2 is built and deployed to `dev`, in the `AIOps` account in us-east-1, and brief 6's checks ran on it on 13–14 Dec 2026: the agent works through the Gateway. Five passed; check 2 passed only in part, because no run reached 25 claim agents.

| Part | Locally | Deployed (`dev`) |
|---|---|---|
| The app (`src/backend/`): `/agent`, `/api` and the handler pages | uvicorn on port 8000, on SQLite in `.local/` | Lambda behind a public Function URL, on Aurora as `insureco_app` (stack `insureco-dev-app`) |
| The handler pages (`dashboard/`) | Vite on 5173, or the app serving `dashboard/dist` | served by the app's Lambda |
| The agent worker (`src/agent/`) | on the laptop, against the local app | on the laptop, against the deployed app, with checkpoints and memory on Aurora as `insureco_agent` |
| The context layer (`src/context_layer/`) | in-process in the worker | in-process on the direct route; the Gateway's `context` Lambda on the Gateway route |
| Memory (`src/memory_store/`) | SQLite with `sqlite-vec` in `.local/` | Aurora schema `agent`; searched in-process on the direct route, or by the Gateway's `memory` Lambda as `insureco_memory` |
| The Gateway, Cognito and the Policy engine | none: the worker works direct | `insureco-dev-gateway` in `insureco-dev-app` |
| Aurora and its role secrets | none | `insureco-dev-data`, filled by `insureco db-init` |
| Transaction Search and the budget | none | `insureco-account` |

The worker takes the Gateway route when `GATEWAY_URL` is set, and the direct route otherwise. Each run records the route it took.

## Built

**Phase 1** (retired by brief 2): a single claim agent that decided one claim in-process, with DeepEval experiments. Only `src/evals/scoring.py`, `checks.py` and `metrics.py` remain, for the app's scorer. The notebooks in `notebooks/` stay as history and aren't kept runnable.

**Phase 2, brief 1a**: the agent-facing part of the app in `src/backend/`, on SQLite, with tests only. It holds the system of record's tables, `insureco seed` and `reset`, and the `/agent` router behind the agent key. That router has the six operations behind the Gateway (the model's five app tools and the harness's `pay_claim`), the four harness-only operations (`start_claim`, `fail_claim`, `record_model_call`, `record_step`), and the Gateway's OpenAPI file at `GET /agent/openapi.json`. There's no handler sign-in, runs, worker, pages or infrastructure yet.

**Phase 2, brief 1b**: handler sign-in with Argon2id passwords, 12-hour sessions in the `session` cookie, the lockout and the Origin check. The `/api` router, guarded by a session, beside the open `/api/health`, `/api/sign-in` and `/api/sign-out`; `GET /api/me` returns the signed-in handler. `/docs`, `/redoc` and `/openapi.json` are off when deployed. `insureco set-password` sets a handler's password. Handlers request dispatches and evaluations (`POST /api/dispatches`, `POST /api/evaluations`): one run at a time, refused while the agent worker is offline, with evaluation copies such as `CLM-1104-E7` that never show in the queue. The agent worker's routes are on `/agent`: `runs/next` (its poll and heartbeat), `runs/{id}/finish` and `runs/stop`. `start_claim` takes the run working the claim, or null for one named claim. Once a run stops, its claim agents can't carry on: the next dispatch resumes their attempts. Finishing a dispatch stores its summary, built from records. Finishing an evaluation stores its measures, scored with Phase 1's `is_right` and `mistake_cost`, so the app imports `src/evals/scoring.py` (and pandas through it), which brief 2 must keep. A handler who can sign off over the limit can sign off a held Payment (`POST /api/claims/{id}/sign-off`), which pays it, and change the approval limit (`PUT /api/settings/approval-limit`). Anyone else gets a 403 saying why. The pages read through `/api` too: the queue (`GET /api/queue`), the latest run and the agent worker's state (`GET /api/runs/current`), the latest dispatch (`GET /api/dispatches/latest`), the evaluations and each one's copies scored beside the handlers' decisions (`GET /api/evaluations`, `GET /api/evaluations/{id}`), a claim in full with its attempts, steps and "Context used" (`GET /api/claims/{id}`), and the settings (`GET /api/settings`).

**Phase 2, brief 2** (merged): the agent worker on the direct route. `src/context_layer/` holds the seven context-layer lookups and `src/memory_store/` the per-customer memory store (`SqliteStore` with `sqlite-vec` in `.local/`, or `PostgresStore` when `AGENT_DATABASE_URL` is set). `src/agent/` is the claim agent: a per-claim LangGraph graph (security check, then the model with its tools, then the Payment, then a save to memory), the harness that works one claim as an attempt, a dispatcher that works a run's claims up to N at once, and the worker that polls `runs/next` every 10 s. `insureco worker` starts it, `insureco work CLM-xxxx` works one named claim with no run, and `insureco reset --agent` clears checkpoints and memory. The app's SQLite transactions now run one at a time and in WAL mode, so claim agents side by side don't lock each other out. There is no Gateway route yet.

Phase 1's three set B runs, the baseline Phase 2's switch-over gate is measured against, are in `data/evals/results/set_b/`.

**Phase 2, brief 3** (merged): the handler pages in `dashboard/` (React, Vite, TypeScript), served by the app from `dashboard/dist` after `npm run build`. The pages are sign-in, the queue (with the agent worker's state and Start dispatch), the latest dispatch, the scoreboard (with Start evaluation), each evaluation, each claim in full (Decision with its Calculation, sign-off, the latest attempt's steps, earlier attempts, "Context used") and settings. They poll every 2 s only while a run is requested or running. `make check` now runs the dashboard's ESLint, Prettier, `tsc` and vitest too. `make dev` starts Vite on 5173 beside the app and sets `APP_ORIGINS` to Vite's origin and the app's own.

**Phase 2, brief 4a** (merged): stacks `insureco-account` (Transaction Search and a $20 monthly budget) and `insureco-dev-data` (Aurora PostgreSQL Serverless v2 at 0–2 ACU, pausing after 5 minutes, public over TLS, and an empty URL secret for each of the three roles). `insureco db-init` sets up the `vector` extension, the schemas `app` and `agent`, and the roles `insureco_app`, `insureco_agent` and the read-only `insureco_memory`, and writes each role's URL to its secret. Its Postgres test runs with `TEST_POSTGRES_URL` set to a throwaway pgvector server's superuser URL and is skipped otherwise.

**Phase 2, brief 4b** (merged): the app on AWS Lambda. Stack `insureco-dev-app` (in `infra/app_stack.py`): one arm64 python3.12 function (1024 MB, 60 s, reserved concurrency 10, or none with `-c reservedConcurrency=off`, which dev uses because its account's Lambda limit is 10, outside any VPC, logs kept 7 days) behind a Function URL with no auth, and two generated agent key secrets. `backend/lambda_handler.py` wraps the app in Mangum and, on a copy's first request, reads the `insureco_app` URL secret and the two keys into the environment variables the app reads locally. Deployed, the app's engine uses `NullPool`. The zip is built by CDK local bundling with npm and uv, no Docker (`infra/app_bundle.py`, now `infra/bundle.py`), for `aarch64-manylinux_2_28`. Every stack, secret and output name is in `src/insureco/names.py`. `insureco env pull --env dev` writes `CLAIMS_AGENT_API`, `CLAIMS_AGENT_API_KEY` and `AGENT_DATABASE_URL` into `.env`, and `insureco env clear` removes them and sets `CLAIMS_AGENT_API_KEY` back to `.env`'s `AGENT_DIRECT_KEY`, for the local app. `seed`, `set-password` and `reset` take `--env dev` to work on the deployed database (`reset --confirm insureco --env dev`).

**Phase 2, brief 5** (merged): `insureco-dev-app` gains the agent's Cognito client (in `infra/gateway.py`): a user pool on the Essentials plan with domain `insureco-dev-<first block of the stack's UUID>`, resource server `insureco` with scope `agent`, and one client with only client credentials and a 60-minute access token. Its V3_0 pre-token trigger (`infra/pre_token.py`, deployed inline) copies `claim_id` and `customer_id` from a token request's `aws_client_metadata` into the access token. The stack outputs `CognitoUserPoolId`, `CognitoClientId` and `CognitoTokenUrl`. It also holds the Gateway's two Lambda targets, each arm64 python3.12 with X-Ray tracing and reserved concurrency 5 (none with `-c reservedConcurrency=off`): `context_layer/lambda_handler.py` (512 MB, 30 s), whose zip carries the seven `context/` files, and `memory_store/lambda_handler.py` (1024 MB, 60 s), which serves `search_memory` over Aurora as `insureco_memory`, reading that role's URL and the OpenAI key from their secrets once per copy. The key's secret, `insureco-dev/openai-key`, is made empty, to be filled by hand. Both handlers take the tool's name from the Gateway's client context and check inputs against the function's signature (`insureco/lambda_target.py`). Their tool schemas are generated at synth from those signatures (`infra/tool_schemas.py`). `infra/bundle.py` (was `app_bundle.py`) builds all three zips. `pytest -m aurora`, with `MEMORY_DATABASE_URL` set, searches the deployed store. The stack also holds the Gateway, `insureco-dev-gateway`. It takes Cognito tokens from the agent's client only, runs MCP with DEBUG errors, and has a Policy engine in LOG_ONLY with one placeholder Cedar policy that lists the four intended rules. Its targets are `app` (the app's OpenAPI with the Function URL as its server, and the gateway key sent bare in `X-API-Key` through an AgentCore Identity API-key provider), `context` and `memory`, so tools are named `app___get_claim` and so on. The Gateway's role may invoke only the two functions and, of the secrets, read only AgentCore Identity's (`bedrock-agentcore-identity!*`), which hold the key's copy: CloudFormation gives no way to name that one secret, a deviation from the brief the user accepted. Its application logs go to `/aws/vendedlogs/bedrock-agentcore/gateway/insureco-dev-gateway`, kept 7 days, and its traces to X-Ray. The app function now traces to X-Ray too. The worker has the Gateway route (`agent/gateway.py`, `mcp_calls.py`, `tokens.py`). With `GATEWAY_URL` set, `insureco worker` and `insureco work` get a Cognito token and list the Gateway's 14 tools at start, exiting with the error if either fails (they need `COGNITO_TOKEN_URL`, `COGNITO_CLIENT_ID` and `COGNITO_CLIENT_SECRET`), and warn without `AGENT_DATABASE_URL`. Without it they work direct, as before. The poll for runs sends the route. Each attempt gets its own token, asked for with its claim and customer, renewed under 5 minutes before expiry, on resume and once after a 401 or 403, and never checkpointed. The model's tools and the payment go through the Gateway as `app___…`, `context___…` and `memory___…`, with the claim's `traceparent` on every request. An `isError` answer reaches the model word for word, except an app status the direct route wouldn't hand the model either, such as a 400 or 401, which fails the attempt on both routes. A Policy refusal (`-32002`) reaches it as "Refused by the Gateway: …" and is recorded as a refusal step labelled as the Gateway's. A refused payment leaves the Payment pending, and the claim keeps its Decision. A second 401 or 403, or a lost connection, fails the attempt. The worker and `insureco work` started together on an empty `agent` schema now set up one at a time, under a Postgres advisory lock. `insureco env pull --env dev` also writes `GATEWAY_URL` and the three `COGNITO_*` settings, reading the client's secret from Cognito, and `env clear` removes them. Brief 5 is deployed to `insureco-dev-app`, and its live check worked CLM-1008 through the Gateway. `infra/bundle.py` names each zip in its bundling environment, so CDK never reuses one function's zip for another, and the memory search never refreshes TTLs, so the read-only `insureco_memory` can run it.

**Phase 2, brief 6** (merged, PR #50, with its last commit on `phase2-6-check-6`): the finish line. Before any check ran, three fixes came from reading the code:
- A claim's checkpoint thread is now `CLM-xxxx/attempt-<id>-<started_at in UTC>`, so a claim worked after `reset --confirm` and `seed` (which start attempt ids again at 1) never resumes an older database's finished checkpoint. An attempt left unclosed under the old thread name starts again on a new thread; `reset --agent` clears the old ones.
- When the app is throttled (a 429, as Lambda answers past its concurrency), a call to it waits and is sent again after 1, 2, 4 and 8 s, on both routes (`agent.app.waited_out`). A throttle that outlasts those waits is `AppRateLimited`, a transient error, so the claim carries on as the same attempt like a model's rate limit.
- The Gateway route reads an app 5xx, like a 4xx, from the Gateway's text into the app's status, so an app 5xx fails the attempt on both routes.

The six checks ran on `dev` after one reset and seed, with the real models, on 13 Dec (check 6 on 14 Dec). `docs/plans/PLAN_6.md` holds each one's evidence.

| Check | Result |
|---|---|
| 1. `insureco work` through the Gateway | Passed: CLM-1001 approved, $420.00, a complete Decision, 17 steps named `app___…` and `context___…` |
| 2. A set A dispatch at N=25 | **In part.** The dispatch ran at 2 claim agents (the page sent 2, not 25). Its summary matched its claims: 49 claims, 26 approved, 9 declined, 14 referred, 9 held, each count equal to the records'. The load of 25 was never applied |
| 3. The routes agree | Passed: tiny set A `right` 6 of 10 on the Gateway, 5 of 10 direct; the two claims decided differently trace to the model, not the route |
| 4. The switch-over gate | Passed: set B through the Gateway, `right` 0.76 (38 of 50) against 0.52, at 10 claim agents |
| 5. Sign-off | Passed: CLM-1003's $3,750.00 held, signed off by HND-01 on its claim page, then paid |
| 6. The Gateway's policy spans | Passed, on the spans the Gateway really emits: no span is named `AuthorizeAction`. In `aws/spans`, 1,962 `AgentCore.Policy.PartiallyAuthorizeActions` spans, each a child of a `ListTools` span, in LOG_ONLY with no tool denied. Each of the 1,963 `AgentCore.Gateway.InvokeTool` spans records `policy.mode` LOG_ONLY, and 1,959 record `authorization_decision` `LOG_ONLY_ASYNC` (the other 4 are tools that answered with an error). That value names the mode, not an allow or a deny: in LOG_ONLY a tool call's check runs asynchronously and leaves no span of its own |

The model calls cost $0.191 by the OpenRouter key's usage ($11.916 before, $12.107 after) and $0.191 by the app's records. AWS cost $1.11 on 13 Dec against $0.57 the day before (Cost Explorer, estimated): Aurora, Cognito (one token request an attempt) and the Gateway account for most of the rise. Not shown by the checks: no run reached 25 claim agents, and nothing was throttled, so the Gateway's texts for an app 429 or 5xx and for a throttled Lambda target are still the assumed ones. OpenRouter answers 402 when the account's credit can't cover the in-flight calls; the attempt fails and the run retries it.

**Phase 2, traces Omni can evaluate** (on `phase2-omni-evals`, from `docs/plans/PLAN_omni-evals.md`, no brief; its live check ran on 15 Dec 2026): OpenInference (`openinference-instrumentation-langchain`) traces the worker's LangChain and LangGraph, on ADOT's tracer provider, loaded by its entry point. The worker's start command sets `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain`, so ADOT's own LangChain instrumentor doesn't run beside it. The claim graph, compiled with the name `claim_agent`, now ends on a `report` node that adds the claim agent's reply, built from the Decision with no model call and no step: the report line, then the Decision's section and reason. Every path that ends with a Decision and no error reaches it, so the reply is the graph's last message. OpenInference marks the `claim_agent` span as `AGENT`, with the claim's first message as its input and the reply as the last message of its output. It sets `session.id` to the attempt's checkpoint thread. In the live check, three set A claims (CLM-1001, CLM-1012, CLM-1002) worked locally under Omni each gave a trace of their own, and `Builtin.Correctness`, `Builtin.Faithfulness` and `ThirdParty.DeepEval.TaskCompletion` scored all three, from 0.85 to 1.0, with no parse errors. The models cost $0.0045. The late model-call spans on a claim reach OpenTelemetry's limit of 128 attributes and lose their oldest, including `input.value`; the plan has the details.

**Phase 2, a Gateway Greenlight can read** (on `phase2-greenlight-targets`, from `docs/plans/PLAN_greenlight-targets.md`, no brief; in progress): the six app operations' method and path are one table, `insureco/app_operations.py`, which the worker's direct route, the stand-in Gateway and the app's Gateway OpenAPI file all read. On the Gateway route, every request also carries `x-amzn-bedrock-agentcore-policy-session-id`, so the Gateway's Policy and AWS Greenlight can group an attempt's calls: one ID for each attempt, a UUID5 of its checkpoint thread, so a resumed attempt keeps it. The start-up check sends one of its own. The ID only groups calls; the token still sets the claim and customer. `src/app_target/lambda_handler.py` is the function the Gateway's `app` target will invoke: it takes the tool's name from the Gateway's client context, sends the call to the app's Function URL (`INSURECO_APP_URL`) with the gateway key, read once per copy from its secret, and raises an app 4xx or 5xx as `Client error: API request failed with status: <code> - <body>` (or `Server error: …`), which the worker reads the status from. The stand-in Gateway in the tests runs it. `request_of` now URL-encodes the claim id in the path on both routes.

## Next

Phase 2 is built from the eight briefs in `docs/briefs/`. Briefs 1a to 5 are merged, and deployed to the `AIOps` account. Brief 6 (the finish line) is merged; its checks ran on the deployed stack, with check 2 passed only in part. Phase 3 moves the agent to AgentCore Runtime.

| Brief | Slice | State |
|---|---|---|
| 1a | The agent-facing app | merged |
| 1b | The handler-facing app | merged |
| 2 | The agent worker, direct route | merged |
| 3 | The handler pages | merged |
| 4a | AWS data | merged |
| 4b | AWS app | merged |
| 5 | The Gateway route | merged |
| 6 | The finish line | merged; check 2 in part |

## How to run it

`uv sync`, then `make hooks` once to turn on the pre-commit hook (ruff and ty). `cd dashboard && npm ci` and `cd infra && npm ci` once. Commands run through uv: `uv run insureco …`, with `--env-file .env` for the worker's commands (`worker`, `work` and `reset --agent`), which read their settings from the environment.

- `make check` runs every check: ruff, ruff format, ty, pytest with at least 80% coverage, the dashboard's ESLint, Prettier, `tsc` and vitest, and `cdk synth --strict` with `-c bundle=skip`. Beyond `npm ci`'s install, it makes no network calls, and it never reads `.env`.
- `make dev` starts the app on port 8000, Vite on 5173 and the agent worker, with `.env` (and `.env.omni` when it's there). It sets `APP_ORIGINS` to Vite's origin and the app's own. It runs all-local only when `.env` holds no pulled settings, after `insureco env clear`.
- **Traces:** the worker exports its traces only under ADOT's `opentelemetry-instrument`, to CloudWatch Omni running locally, whose settings are in `.env.omni`. `make dev` starts it that way. Started on its own, it is:

  ```
  AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain uv run --env-file .env --env-file .env.omni opentelemetry-instrument insureco worker
  ```

### Locally

1. `.env` holds `AGENT_DIRECT_KEY` (the key the app accepts from the worker), `CLAIMS_AGENT_API_KEY` (the same value), `OPENROUTER_API_KEY`, and `OPENAI_API_KEY` for memory embeddings. `AGENT_GATEWAY_KEY` is optional locally, since there's no Gateway.
2. `uv run insureco seed` creates the app's tables and seeds them, insert-if-absent (SQLite in `.local/` unless `DATABASE_URL` is set). There are no migrations: a database seeded before a schema change needs `uv run insureco reset --confirm local` and a reseed.
3. Seeded handlers can't sign in until they have a password: `uv run insureco set-password HND-01`, or, on local SQLite only, set `HANDLER_SEED_PASSWORD` (12 characters or more) before `insureco seed`. While it is set, every `insureco seed` sets every handler's password to it again.
4. `make dev`, then sign in at `http://localhost:5173`.

### Deployed

1. `aws sso login --profile AIOps`, and `export AWS_PROFILE=AIOps AWS_REGION=us-east-1` in each shell that runs the commands below: with other default credentials, `env pull` reads another account and says the stack has no `AppUrl` output. Deploying, and putting the OpenAI key into `insureco-dev/openai-key` by hand, are in `infra/README.md`.
2. `uv run insureco seed --env dev` and `uv run insureco set-password HND-xx --env dev` work on the deployed database. `uv run insureco reset --confirm insureco --env dev` drops its tables; `insureco` is the database's name.
3. `uv run insureco env pull --env dev` writes `CLAIMS_AGENT_API`, `CLAIMS_AGENT_API_KEY`, `AGENT_DATABASE_URL`, `GATEWAY_URL` and the three `COGNITO_*` settings into `.env`.
4. Start the worker with the command under **Traces** above. It takes the Gateway route: it lists the Gateway's 14 tools and gets a token as it starts, and exits if either fails. To work direct against the deployed app, start it with `GATEWAY_URL=` (empty) in front.
5. The first time the worker starts on an empty `agent` schema, it creates the store's tables. Run `db-init` again then (`infra/README.md`, "Fill the database"), so `insureco_memory` can read them; until then the memory Lambda finds nothing.
6. Sign in on the Function URL (the stack's `AppUrl` output) and start dispatches and evaluations from the pages.
7. `uv run insureco env clear` removes the pulled settings and sets `CLAIMS_AGENT_API_KEY` back to `AGENT_DIRECT_KEY`'s value, for the local app.

### Commands

Each runs as `uv run insureco …`.

| Command | What it does |
|---|---|
| `insureco seed [--env dev]` | Creates the app's tables and inserts the seed data, insert-if-absent |
| `insureco reset --confirm <database> [--env dev]` | Drops the app's tables: `local` for SQLite, or the Postgres database's name. Never touches the agent's |
| `insureco reset --agent` | Clears the worker's checkpoints and memory: in `.local/`, or on Aurora when `.env`'s `AGENT_DATABASE_URL` is passed in (`uv run --env-file .env`) |
| `insureco set-password HND-xx [--env dev]` | Prompts for a handler's password, or reads it from stdin, and stores its hash |
| `insureco worker` | Starts the agent worker, which polls the app for runs every 10 s |
| `insureco work CLM-xxxx` | Works one named claim, with no run |
| `insureco db-init [--rotate]` | Sets up Aurora's extension, schemas, roles and role secrets, as master (`ADMIN_DATABASE_URL` in the shell) |
| `insureco env pull --env dev` / `insureco env clear` | Writes the deployed settings into `.env`, or removes them |
| `pytest -m aurora` | With `MEMORY_DATABASE_URL` set, searches the deployed memory store |
