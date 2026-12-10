# Status

## Built

**Phase 1**: a single claim agent in `src/agent/` that decides one claim in-process from the files in `data/`, with DeepEval experiments in `src/evals/` and the notebooks in `notebooks/`.

**Phase 2, brief 1a**: the agent-facing part of the app in `src/backend/`, on SQLite, with tests only. It holds the system of record's tables, `insureco seed` and `reset`, and the `/agent` router behind the agent key. That router has the six operations the model's tools use, the four harness-only operations (`start_claim`, `fail_claim`, `record_model_call`, `record_step`), and the Gateway's OpenAPI file at `GET /agent/openapi.json`. There's no handler sign-in, runs, worker, pages or infrastructure yet.

Phase 1's three set B runs, the baseline Phase 2's switch-over gate is measured against, are in `data/evals/results/set_b/`.

## Next

Phase 2 is being built from the eight briefs in `docs/briefs/`. Brief 1b comes next, once 1a is merged; brief 4a can run alongside. Brief 2 retires Phase 1's agent.

| Brief | Slice | State |
|---|---|---|
| 1a | The agent-facing app | built on `phase2-1a-agent-facing-app`, waiting for review |
| 1b | The handler-facing app | not started |
| 2 | The agent worker, direct route | not started |
| 3 | The handler pages | not started |
| 4a | AWS data | not started |
| 4b | AWS app | not started |
| 5 | The Gateway route | not started |
| 6 | The finish line | not started |

## How to run it

`uv sync`, then `make hooks` once to turn on the pre-commit hook (ruff and ty).

- `make check` runs every check: ruff, ruff format, ty, and pytest with at least 80% coverage. It needs no network and never reads `.env`.
- `insureco seed` creates the app's tables and seeds them, insert-if-absent (SQLite in `.local/` unless `DATABASE_URL` is set). `insureco reset --confirm local` drops them.
- `make dev` starts the app on port 8000. Set `AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY` to call `/agent` with `X-API-Key`.
- Phase 1's paid evals run with `uv run pytest -m eval`.
