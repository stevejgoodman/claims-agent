# Status

## Built

**Phase 1** (retired by brief 2): a single claim agent that decided one claim in-process, with DeepEval experiments. Only `src/evals/scoring.py`, `checks.py` and `metrics.py` remain, for the app's scorer. The notebooks in `notebooks/` stay as history and aren't kept runnable.

**Phase 2, brief 1a**: the agent-facing part of the app in `src/backend/`, on SQLite, with tests only. It holds the system of record's tables, `insureco seed` and `reset`, and the `/agent` router behind the agent key. That router has the six operations the model's tools use, the four harness-only operations (`start_claim`, `fail_claim`, `record_model_call`, `record_step`), and the Gateway's OpenAPI file at `GET /agent/openapi.json`. There's no handler sign-in, runs, worker, pages or infrastructure yet.

**Phase 2, brief 1b**: handler sign-in with Argon2id passwords, 12-hour sessions in the `session` cookie, the lockout and the Origin check. The `/api` router, guarded by a session, beside the open `/api/health`, `/api/sign-in` and `/api/sign-out`; `GET /api/me` returns the signed-in handler. `/docs`, `/redoc` and `/openapi.json` are off when deployed. `insureco set-password` sets a handler's password. Handlers request dispatches and evaluations (`POST /api/dispatches`, `POST /api/evaluations`): one run at a time, refused while the agent worker is offline, with evaluation copies such as `CLM-1104-E7` that never show in the queue. The agent worker's routes are on `/agent`: `runs/next` (its poll and heartbeat), `runs/{id}/finish` and `runs/stop`. `start_claim` takes the run working the claim, or null for one named claim. Once a run stops, its claim agents can't carry on: the next dispatch resumes their attempts. Finishing a dispatch stores its summary, built from records. Finishing an evaluation stores its measures, scored with Phase 1's `is_right` and `mistake_cost`, so the app imports `src/evals/scoring.py` (and pandas through it), which brief 2 must keep. A handler who can sign off over the limit can sign off a held Payment (`POST /api/claims/{id}/sign-off`), which pays it, and change the approval limit (`PUT /api/settings/approval-limit`). Anyone else gets a 403 saying why. The pages read through `/api` too: the queue (`GET /api/queue`), the latest run and the agent worker's state (`GET /api/runs/current`), the latest dispatch (`GET /api/dispatches/latest`), the evaluations and each one's copies scored beside the handlers' decisions (`GET /api/evaluations`, `GET /api/evaluations/{id}`), a claim in full with its attempts, steps and "Context used" (`GET /api/claims/{id}`), and the settings (`GET /api/settings`).

**Phase 2, brief 2** (merged): the agent worker on the direct route. `src/context_layer/` holds the seven context-layer lookups and `src/memory_store/` the per-customer memory store (`SqliteStore` with `sqlite-vec` in `.local/`, or `PostgresStore` when `AGENT_DATABASE_URL` is set). `src/agent/` is the claim agent: a per-claim LangGraph graph (security check, then the model with its tools, then the Payment, then a save to memory), the harness that works one claim as an attempt, a dispatcher that works a run's claims up to N at once, and the worker that polls `runs/next` every 10 s. `insureco worker` starts it, `insureco work CLM-xxxx` works one named claim with no run, and `insureco reset --agent` clears checkpoints and memory. The app's SQLite transactions now run one at a time and in WAL mode, so claim agents side by side don't lock each other out. There is no Gateway route yet.

Phase 1's three set B runs, the baseline Phase 2's switch-over gate is measured against, are in `data/evals/results/set_b/`.

**Phase 2, brief 3** (merged): the handler pages in `dashboard/` (React, Vite, TypeScript), served by the app from `dashboard/dist` after `npm run build`. The pages are sign-in, the queue (with the agent worker's state and Start dispatch), the latest dispatch, the scoreboard (with Start evaluation), each evaluation, each claim in full (Decision with its Calculation, sign-off, the latest attempt's steps, earlier attempts, "Context used") and settings. They poll every 2 s only while a run is requested or running. `make check` now runs the dashboard's ESLint, Prettier, `tsc` and vitest too. `make dev` starts Vite on 5173 beside the app and sets `APP_ORIGINS` to Vite's origin and the app's own.

## Next

Phase 2 is being built from the eight briefs in `docs/briefs/`. Briefs 1a to 3 are merged. Brief 4a (AWS data) is built and deployed to the `AIOps` account (stacks `insureco-account` and `insureco-dev-data`, filled by `insureco db-init`), and brief 4b follows it. The role secrets hold the URLs; run `db-init` again after the worker first starts.

| Brief | Slice | State |
|---|---|---|
| 1a | The agent-facing app | merged |
| 1b | The handler-facing app | merged |
| 2 | The agent worker, direct route | merged |
| 3 | The handler pages | merged |
| 4a | AWS data | in progress (built and live-checked; awaiting merge) |
| 4b | AWS app | not started |
| 5 | The Gateway route | not started |
| 6 | The finish line | not started |

## How to run it

`uv sync`, then `make hooks` once to turn on the pre-commit hook (ruff and ty).

- `make check` runs every check: ruff, ruff format, ty, and pytest with at least 80% coverage. It needs no network and never reads `.env`.
- `insureco seed` creates the app's tables and seeds them, insert-if-absent (SQLite in `.local/` unless `DATABASE_URL` is set). `insureco reset --confirm local` drops them. There are no migrations: a database seeded before brief 1b needs a reset and a reseed.
- Seeded handlers can't sign in until they have a password: `insureco set-password HND-01`, or set `HANDLER_SEED_PASSWORD` (12 characters or more) before `insureco seed` on SQLite. While it is set, every `insureco seed` sets every handler's password to it again, over any set with `set-password`.
- `insureco db-init [--rotate]` sets up the Aurora cluster's roles, schemas and secrets (`ADMIN_DATABASE_URL` in the shell, AWS credentials). Its Postgres test runs with `TEST_POSTGRES_URL` set to a throwaway pgvector server's superuser URL and is skipped otherwise.
- `make dev` starts the app on port 8000 and the agent worker. The worker needs `CLAIMS_AGENT_API_KEY` (the same value as the app's `AGENT_DIRECT_KEY`) and `OPENROUTER_API_KEY`, and `OPENAI_API_KEY` for memory embeddings, in `.env`. Set `AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY` to call `/agent` with `X-API-Key`. Handler actions need an `Origin` listed in `APP_ORIGINS` (comma-separated), such as `http://localhost:5173`.
