# Status

## Built

**Phase 1** (retired by brief 2): a single claim agent that decided one claim in-process, with DeepEval experiments. Only `src/evals/scoring.py`, `checks.py` and `metrics.py` remain, for the app's scorer. The notebooks in `notebooks/` stay as history and aren't kept runnable.

**Phase 2, brief 1a**: the agent-facing part of the app in `src/backend/`, on SQLite, with tests only. It holds the system of record's tables, `insureco seed` and `reset`, and the `/agent` router behind the agent key. That router has the six operations the model's tools use, the four harness-only operations (`start_claim`, `fail_claim`, `record_model_call`, `record_step`), and the Gateway's OpenAPI file at `GET /agent/openapi.json`. There's no handler sign-in, runs, worker, pages or infrastructure yet.

**Phase 2, brief 1b**: handler sign-in with Argon2id passwords, 12-hour sessions in the `session` cookie, the lockout and the Origin check. The `/api` router, guarded by a session, beside the open `/api/health`, `/api/sign-in` and `/api/sign-out`; `GET /api/me` returns the signed-in handler. `/docs`, `/redoc` and `/openapi.json` are off when deployed. `insureco set-password` sets a handler's password. Handlers request dispatches and evaluations (`POST /api/dispatches`, `POST /api/evaluations`): one run at a time, refused while the agent worker is offline, with evaluation copies such as `CLM-1104-E7` that never show in the queue. The agent worker's routes are on `/agent`: `runs/next` (its poll and heartbeat), `runs/{id}/finish` and `runs/stop`. `start_claim` takes the run working the claim, or null for one named claim. Once a run stops, its claim agents can't carry on: the next dispatch resumes their attempts. Finishing a dispatch stores its summary, built from records. Finishing an evaluation stores its measures, scored with Phase 1's `is_right` and `mistake_cost`, so the app imports `src/evals/scoring.py` (and pandas through it), which brief 2 must keep. A handler who can sign off over the limit can sign off a held Payment (`POST /api/claims/{id}/sign-off`), which pays it, and change the approval limit (`PUT /api/settings/approval-limit`). Anyone else gets a 403 saying why. The pages read through `/api` too: the queue (`GET /api/queue`), the latest run and the agent worker's state (`GET /api/runs/current`), the latest dispatch (`GET /api/dispatches/latest`), the evaluations and each one's copies scored beside the handlers' decisions (`GET /api/evaluations`, `GET /api/evaluations/{id}`), a claim in full with its attempts, steps and "Context used" (`GET /api/claims/{id}`), and the settings (`GET /api/settings`).

**Phase 2, brief 2** (merged): the agent worker on the direct route. `src/context_layer/` holds the seven context-layer lookups and `src/memory_store/` the per-customer memory store (`SqliteStore` with `sqlite-vec` in `.local/`, or `PostgresStore` when `AGENT_DATABASE_URL` is set). `src/agent/` is the claim agent: a per-claim LangGraph graph (security check, then the model with its tools, then the Payment, then a save to memory), the harness that works one claim as an attempt, a dispatcher that works a run's claims up to N at once, and the worker that polls `runs/next` every 10 s. `insureco worker` starts it, `insureco work CLM-xxxx` works one named claim with no run, and `insureco reset --agent` clears checkpoints and memory. The app's SQLite transactions now run one at a time and in WAL mode, so claim agents side by side don't lock each other out. There is no Gateway route yet.

Phase 1's three set B runs, the baseline Phase 2's switch-over gate is measured against, are in `data/evals/results/set_b/`.

**Phase 2, brief 3** (merged): the handler pages in `dashboard/` (React, Vite, TypeScript), served by the app from `dashboard/dist` after `npm run build`. The pages are sign-in, the queue (with the agent worker's state and Start dispatch), the latest dispatch, the scoreboard (with Start evaluation), each evaluation, each claim in full (Decision with its Calculation, sign-off, the latest attempt's steps, earlier attempts, "Context used") and settings. They poll every 2 s only while a run is requested or running. `make check` now runs the dashboard's ESLint, Prettier, `tsc` and vitest too. `make dev` starts Vite on 5173 beside the app and sets `APP_ORIGINS` to Vite's origin and the app's own.

**Phase 2, brief 4b** (merged): the app on AWS Lambda. Stack `insureco-dev-app` (in `infra/app_stack.py`): one arm64 python3.12 function (1024 MB, 60 s, reserved concurrency 10, or none with `-c reservedConcurrency=off`, which dev uses because its account's Lambda limit is 10, outside any VPC, logs kept 7 days) behind a Function URL with no auth, and two generated agent key secrets. `backend/lambda_handler.py` wraps the app in Mangum and, on a copy's first request, reads the `insureco_app` URL secret and the two keys into the environment variables the app reads locally. Deployed, the app's engine uses `NullPool`. The zip is built by CDK local bundling with npm and uv, no Docker (`infra/app_bundle.py`), for `aarch64-manylinux_2_28`. Every stack, secret and output name is in `src/insureco/names.py`. `insureco env pull --env dev` writes `CLAIMS_AGENT_API`, `CLAIMS_AGENT_API_KEY` and `AGENT_DATABASE_URL` into `.env`, and `insureco env clear` removes them and sets `CLAIMS_AGENT_API_KEY` back to `.env`'s `AGENT_DIRECT_KEY`, for the local app. `seed`, `set-password` and `reset` take `--env dev` to work on the deployed database (`reset --confirm insureco --env dev`).

**Phase 2, brief 5** (in progress on `phase2-5-gateway-route`): `insureco-dev-app` gains the agent's Cognito client (in `infra/gateway.py`): a user pool on the Essentials plan with domain `insureco-dev-<first block of the stack's UUID>`, resource server `insureco` with scope `agent`, and one client with only client credentials and a 60-minute access token. Its V3_0 pre-token trigger (`infra/pre_token.py`, deployed inline) copies `claim_id` and `customer_id` from a token request's `aws_client_metadata` into the access token. The stack outputs `CognitoUserPoolId`, `CognitoClientId` and `CognitoTokenUrl`.

## Next

Phase 2 is being built from the eight briefs in `docs/briefs/`. Briefs 1a to 3 are merged. Brief 4a (AWS data) is merged and deployed to the `AIOps` account (stacks `insureco-account` and `insureco-dev-data`, filled by `insureco db-init`). Brief 4b (AWS app) is merged and deployed as `insureco-dev-app`. Brief 5 (the Gateway route) is being built. The worker and `insureco work`, started together on an empty `agent` schema, both run LangGraph's `setup()` and one fails on a migration key; start one first. Brief 5 should look at this.

| Brief | Slice | State |
|---|---|---|
| 1a | The agent-facing app | merged |
| 1b | The handler-facing app | merged |
| 2 | The agent worker, direct route | merged |
| 3 | The handler pages | merged |
| 4a | AWS data | merged |
| 4b | AWS app | merged |
| 5 | The Gateway route | in progress |
| 6 | The finish line | not started |

## How to run it

`uv sync`, then `make hooks` once to turn on the pre-commit hook (ruff and ty).

- `make check` runs every check: ruff, ruff format, ty, and pytest with at least 80% coverage. It needs no network and never reads `.env`.
- `insureco seed` creates the app's tables and seeds them, insert-if-absent (SQLite in `.local/` unless `DATABASE_URL` is set). `insureco reset --confirm local` drops them. There are no migrations: a database seeded before brief 1b needs a reset and a reseed.
- Seeded handlers can't sign in until they have a password: `insureco set-password HND-01`, or set `HANDLER_SEED_PASSWORD` (12 characters or more) before `insureco seed` on SQLite. While it is set, every `insureco seed` sets every handler's password to it again, over any set with `set-password`.
- `insureco db-init [--rotate]` sets up the Aurora cluster's roles, schemas and secrets (`ADMIN_DATABASE_URL` in the shell, AWS credentials). Its Postgres test runs with `TEST_POSTGRES_URL` set to a throwaway pgvector server's superuser URL and is skipped otherwise.
- `make check` synths the CDK app with `-c bundle=skip`, which builds no zip. A real `cdk synth`, `diff` or `deploy` builds the app's zip and needs `npm` and `uv`; see `infra/README.md` for deploying `InsurecoDevApp`.
- To work against the deployed app: `insureco seed --env dev` and `insureco set-password HND-xx --env dev` on its database, then `insureco env pull --env dev` and `uv run --env-file .env insureco worker`. `insureco env clear` goes back to all-local.
- `make dev` starts the app on port 8000 and the agent worker. The worker needs `CLAIMS_AGENT_API_KEY` (the same value as the app's `AGENT_DIRECT_KEY`) and `OPENROUTER_API_KEY`, and `OPENAI_API_KEY` for memory embeddings, in `.env`. Set `AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY` to call `/agent` with `X-API-Key`. Handler actions need an `Origin` listed in `APP_ORIGINS` (comma-separated), such as `http://localhost:5173`.
