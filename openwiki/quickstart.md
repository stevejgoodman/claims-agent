---
type: repository navigation guide
title: InsureCo Repository Wiki Quickstart
description: Route a coding agent from repository orientation to the architecture, workflow, operations, integration, and testing page that matches a claims-platform change. Summarizes where the app, worker, Gateway, persistence, dashboard, and checks fit before source inspection.
tags: [quickstart, repository, navigation, claims-platform]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-92213ed5a126dae5462870eb
    resource: repo://docs/PROCESS.md
  - id: openwiki-source-fb45529fa7308c451b36f591
    resource: repo://docs/STATUS.md
  - id: openwiki-source-c3a5d707312e402f39735666
    resource: repo://docs/TECH-STACK.md
  - id: openwiki-source-012f2c78e3b1446dfc35803f
    resource: repo://Makefile
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
  - id: openwiki-source-a1f65ba664ac406028ea1382
    resource: repo://src/backend/main.py
  - id: openwiki-source-f1527e6e8c302c234151684b
    resource: repo://src/insureco/cli.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# InsureCo Repository Wiki Quickstart

Use this page as a route into the wiki, not as a substitute for source and tests. The repository is a fictional travel-insurance claims platform. The FastAPI app is the system of record; the claim agent is a LangGraph worker; and the worker can call the app and supporting services directly or through an AgentCore Gateway. Local development uses SQLite and a laptop worker. The deployed `dev` arrangement uses Lambda, Aurora, and a laptop worker connected to the Gateway.

## Start with repository orientation

Before planning or changing product code, read these files in order:

1. `docs/INTENT.md` for business intent and the current “Start here” requirements.
2. `docs/TECH-STACK.md` for process boundaries, dependencies, routes, persistence, and tracing.
3. `docs/CODING-STANDARDS.md` for implementation rules.
4. `docs/PROCESS.md` for planning, building, review, and validation.
5. `GLOSSARY.md` for domain terms such as Decision, Payment, Attempt, Run, Route, and Evaluation copy.
6. `docs/STATUS.md` for the built phase, deployed status, known gaps, and commands.

For a feature slice, also read its brief in `docs/briefs/`, the briefs' `README.md`, and every ADR named by that brief. Treat source code and tests as authoritative when they disagree with status prose or generated wiki text.

The main command is `uv run insureco ...`. Keep local secrets in `.env`; do not commit them. `make check` is the repository-wide quiet check: Python lint, formatting, type checking, tests and coverage, dashboard checks, and strict CDK synthesis. It does not read `.env`.

## Choose the route by the change

| If the task changes… | Read this page first | Then inspect |
|---|---|---|
| Process placement, local/deployed boundaries, or the end-to-end topology | [System Overview and Runtime Topology](architecture/system-overview.md) | `src/backend/`, `src/agent/`, `infra/`, and the relevant integration tests |
| The claim agent, LangGraph nodes, tools, security screen, model loop, Payment, memory, or tracing | [Agent Worker and Claim Graph](architecture/agent-runtime.md) | `src/agent/claim_graph.py`, `harness.py`, `dispatcher.py`, `worker.py`, and `tests/agent/` |
| FastAPI routes, app authorization, domain records, Decisions, Payments, or transactions | [Backend System of Record and Public Surfaces](architecture/backend-system-of-record.md) | `src/backend/main.py`, `agent_routes.py`, `api_routes.py`, `models.py`, and `tests/backend/` |
| Checkpoints, customer memory, SQLite/Aurora schemas, resets, or lifecycle ownership | [State, Checkpoints, and Persistence](architecture/state-and-persistence.md) | `src/agent/persistence.py`, `src/memory_store/`, `src/backend/database.py`, and persistence tests |
| Claims, Decisions, Attempts, payouts, held Payments, sign-off, or retry idempotency | [Claims, Decisions, Attempts, and Payments](concepts/claims-decisions-and-payments.md) | backend decision, attempt, payout, and payment code plus its tests |
| Dispatches, evaluations, queue selection, concurrency, or run summaries | [Dispatch, Evaluation, and Claim Run Workflow](workflows/claim-run.md) | `src/backend/runs.py`, `src/agent/dispatcher.py`, `src/agent/worker.py`, and run tests |
| Retry, resume, stop, rate-limit, Gateway, or app-failure behavior | [Retries, Restarts, Stops, and Failure Handling](workflows/failure-recovery.md) | `src/agent/app.py`, `gateway.py`, `worker.py`, backend run state, and failure tests |
| Handler sessions, same-origin checks, roles, agent-key separation, or sign-off | [Handler Authentication, Authorization, and Sign-off](workflows/handler-sign-in-and-sign-off.md) | `src/backend/sessions.py`, `handler_guard.py`, `agent_key.py`, `api_rules.py`, and auth tests |
| Gateway tools, Cognito metadata, Lambda targets, secrets, tracing, or CDK stacks | [AgentCore Gateway, Cognito, Lambda Targets, and AWS Infrastructure](integrations/gateway-and-aws.md) | `infra/`, `src/agent/gateway.py`, `tokens.py`, `mcp_calls.py`, and Gateway tests |
| `uvicorn`, Vite, worker startup, environment switching, seed/reset, or deployed operation | [Local Development, Deployment, and Environment Switching](operations/local-and-deployed.md) | `Makefile`, `src/insureco/cli.py`, `docs/STATUS.md`, and `infra/README.md` |
| Unit, integration, dashboard, evaluation, trace, coverage, lint/type, or CDK validation | [Testing, Evaluation, and Observability](testing/validation.md) | `Makefile`, `pyproject.toml`, `tests/`, `dashboard/`, and `infra/` test/configuration |

## Mental model for change planning

The app owns business records and the public `/agent` and `/api` surfaces. The worker owns claim-agent orchestration and polls the app for runs. A worker uses one route for a run: direct HTTP plus in-process context and memory, or MCP through the Gateway with `app`, `context`, and `memory` targets. Checkpoints and customer memory belong to the agent persistence layer, while handler-visible attempts, steps, model calls, and run summaries remain app records. The [system overview](architecture/system-overview.md) is the best starting point when a change crosses more than one of these boundaries.

A safe investigation normally follows this order:

1. Identify the owner of the state or behavior in the routing table.
2. Read its entrypoint, callers, callees, and adjacent tests.
3. Trace the direct and Gateway paths if the change touches a tool, Payment, context lookup, or memory operation.
4. Check lifecycle and failure semantics before changing retries, run claiming, checkpoint threads, or database writes.
5. Run the narrowest focused tests first, then `make check` before presenting the change.

## Operational guardrails

- `make dev` starts the app on port 8000, the dashboard on port 5173, and the worker. Use `insureco env clear` first for an all-local run; a pulled `.env` points the worker at the deployed stack.
- `uv run insureco seed` creates app tables and seed data. There are no migrations; after an app schema change, the documented reset-and-reseed procedure is required.
- `uv run insureco reset --confirm local` resets the app database. `uv run insureco reset --agent` clears agent checkpoints and memory instead; these are separate stores.
- `uv run insureco env pull --env dev` changes `.env` to deployed settings. AWS resource-changing actions, including deployment, require explicit approval; use the operations and infrastructure pages before running them.
- Live model evaluations and deployed/Aurora checks can cost money and may alter data. Follow the brief's listed live check and record its result; do not treat the status page's partial load check as proof that 25 concurrent claim agents work.

## Page map maintenance

When architecture, workflow, operations, integration, or testing responsibilities move, update this routing map and the linked destination page together. Keep links relative to this page, and prefer the source implementation and focused tests over generated documentation or historical status claims.
