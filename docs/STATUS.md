# Status

## Built

**Phase 1** only: a single claim agent in `src/agent/` that decides one claim in-process from the files in `data/`, with DeepEval experiments in `src/evals/` and the notebooks in `notebooks/`. There's no app, worker, handler pages or infrastructure yet.

Phase 1's three set B runs, the baseline Phase 2's switch-over gate is measured against, are in `data/evals/results/set_b/`.

## Next

Phase 2 is designed and ready to build, as the eight briefs in `docs/briefs/`. Start with brief 1a; brief 4a can run alongside it. Brief 2 retires Phase 1's agent.

| Brief | Slice | State |
|---|---|---|
| 1a | The agent-facing app | in progress: phases 1–6 of 6 built (the checks; the tables and derived place; seeding; the agent key, `start_claim`, the reads and `calculate_payout`; Decisions and Payments; the harness operations and the Gateway's OpenAPI file); the whole-branch review is next |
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
- `make dev` starts the app on port 8000.
- Phase 1's paid evals run with `uv run pytest -m eval`.
