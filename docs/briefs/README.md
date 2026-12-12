# Phase 2 briefs

Phase 2 puts the claim agent's tools, payments, context layer and memory behind an AgentCore Gateway with identity and policy controls, while the agent's orchestration stays on the laptop. Each brief below is one slice of that build, handed to one build session. A brief says what must be true when its slice is done and how to check it. The build session turns it into a plan and builds it, as `docs/PROCESS.md` describes.

Every decision a slice needs is in its brief, this file, `docs/TECH-STACK.md` and the ADRs the brief names. The design tickets the briefs link are background: read one only to understand why.

## The slices

| Brief | Slice | Waits on | Runs alongside |
|---|---|---|---|
| [1a](1a-agent-facing-app.md) | The agent-facing app, local | — | 4a |
| [1b](1b-handler-facing-app.md) | The handler-facing app, local | 1a | 4a |
| [2](2-agent-worker.md) | The agent worker, local, direct route | 1b | 3 |
| [3](3-handler-pages.md) | The handler pages | 1b | 2 |
| [4a](4a-aws-data.md) | AWS data | — | 1a, 1b |
| [4b](4b-aws-app.md) | AWS app | 2, 3, 4a | — |
| [5](5-gateway-route.md) | The Gateway route | 4b | — |
| [6](6-finish-line.md) | The finish line | 5 | — |

Each slice is a branch from `main` (`phase2-<brief>-…`) and a pull request, merged before any slice that waits on it starts.

## Where things live

| Path | What | Dependency group |
|---|---|---|
| `src/backend/` | The FastAPI app: the system of record, `/agent` for the agent, `/api` for the handler pages | `server` |
| `src/agent/` | The agent worker and its harness: claim graphs, the security check, the two routes, the tools | the project's own |
| `src/context_layer/` | The seven context-layer lookups over `context/`, and later their Lambda handler | `context` |
| `src/memory_store/` | The memory store's shared settings (embedding model, dimensions, per-customer namespace, result shape), and later the memory Lambda's handler | `memory` |
| `src/evals/` | Phase 1's `scoring.py`, `checks.py` and `metrics.py`, kept for the app's evaluation scorer | `server` |
| `dashboard/` | The handler pages: React, Vite and TypeScript | npm |
| `infra/` | CDK in Python: the three stacks, the RDS CA bundle in `infra/certs/` | `infra` |
| `context/` | Data governance's seven files. Read them; never change their content | — |
| `data/` | InsureCo's seed data and the labeled sets' sources | — |
| `tests/` | Every test, by package (`tests/backend/`, `tests/agent/`, …) | `dev` |

## Commands

One `insureco` command (a `[project.scripts]` entry) holds the product's commands. Each subcommand belongs to the slice that first needs it:

| Command | What it does | Slice |
|---|---|---|
| `insureco seed` | Creates the app's tables and inserts the seed data, insert-if-absent | 1a |
| `insureco reset --confirm <env>` | Drops the app's tables, for a reseed. Never touches the agent's | 1a |
| `insureco set-password HND-xx` | Prompts for a handler's password, or reads it from stdin, and stores its hash | 1b |
| `insureco worker` | Starts the agent worker | 2 |
| `insureco work CLM-xxxx` | Works one named claim, with no run | 2 |
| `insureco reset --agent` | Clears checkpoints and memory | 2 |
| `insureco db-init [--rotate]` | Creates the `vector` extension, the schemas and the roles on Aurora, as master, idempotently | 4a |
| `insureco env pull --env dev` / `insureco env clear` | Writes the deployed settings into `.env`, or removes them | 4b |

`make check` runs every check and `make dev` starts the app, the dashboard's dev server and the worker. `docs/PROCESS.md` says what `make check` runs.

## Settings

The app and the worker each fall back to SQLite on their own when their database URL isn't set, so everything runs on a laptop with no AWS.

| Variable | Read by | What |
|---|---|---|
| `DATABASE_URL` | the app, `seed`, `reset` | Aurora as `insureco_app`; unset means a SQLite file in `.local/` |
| `AGENT_DATABASE_URL` | the worker | Aurora as `insureco_agent`, for checkpoints and memory; unset means SQLite files in `.local/` |
| `MEMORY_DATABASE_URL` | `pytest -m aurora` | Aurora as `insureco_memory`, read-only. The memory Lambda reads the same URL from its secret |
| `ADMIN_DATABASE_URL` | `db-init` only | The master user. Never kept in `.env` |
| `AGENT_DIRECT_KEY`, `AGENT_GATEWAY_KEY` | the app | The two agent API keys it accepts. On Lambda, from Secrets Manager |
| `CLAIMS_AGENT_API` | the worker | The app's URL; unset means `http://localhost:8000` |
| `CLAIMS_AGENT_API_KEY` | the worker | The direct agent key |
| `APP_ORIGINS` | the app, locally only | Origins allowed on handler actions, such as Vite's dev server |
| `HANDLER_SEED_PASSWORD` | `seed`, locally only | Sets every seeded handler's password |
| `OPENROUTER_API_KEY` | the worker | The claim agent's and the security check's models |
| `OPENAI_API_KEY` | the worker; the memory Lambda from its secret | Embeddings, `text-embedding-3-small` |
| `SECURITY_CHECK_MODEL` | the worker | The security check's model |
| `GATEWAY_URL` | the worker | Set means the Gateway route; unset means direct |
| `COGNITO_CLIENT_ID`, `COGNITO_CLIENT_SECRET`, `COGNITO_TOKEN_URL` | the worker | The agent's Cognito client, for per-attempt tokens on the Gateway route |

## Rules every slice keeps

- Tests never call a model, AWS, the Gateway or OpenAI, and `make check` never reads `.env`. Tests use SQLite, a stub model, fake embeddings and stand-ins.
- Every `/agent` operation follows undercover's API rules: an `operationId`, a one-line description, no optional inputs and no header parameters.
- Money is a JSON `number`, rounded to the cent in the app. Amounts are US dollars.
- The glossary's words are the code's words: a Decision, a Payment, an Attempt, a Run, a Step, a Route.
- The code follows `docs/CODING-STANDARDS.md`.
- Live checks spend real money. Run only the ones the brief lists, and report what they spent.
