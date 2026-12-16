---
type: system architecture
title: System Overview and Runtime Topology
description: Explains the claims platform's process boundaries, local and deployed placement, and the direct and AgentCore Gateway routes. Covers ownership, persistence, lifecycle, and the current boundary between the laptop worker and AWS services.
tags: [architecture, runtime-topology, claims-platform, agentcore, aws]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-a2371d6362e5db4bc834ad03
    resource: repo://CLAUDE.md
  - id: openwiki-source-c3a5d707312e402f39735666
    resource: repo://docs/TECH-STACK.md
  - id: openwiki-source-aecb5d20713089a466c4ed4a
    resource: repo://infra/app_stack.py
  - id: openwiki-source-ee383815c5f492714ab08acb
    resource: repo://infra/app.py
  - id: openwiki-source-b4dd35b405ae216c1d89ac03
    resource: repo://infra/gateway.py
  - id: openwiki-source-d92c77278e2cd7a021c7d331
    resource: repo://src/agent/app.py
  - id: openwiki-source-26f14a6d19dc6bd990c0189a
    resource: repo://src/agent/cli.py
  - id: openwiki-source-d5af7c2a0a3251498b720a45
    resource: repo://src/agent/gateway.py
  - id: openwiki-source-8c3c441c14c5017d94a52356
    resource: repo://src/agent/persistence.py
  - id: openwiki-source-8cbd8915a9c58eb2cde5b246
    resource: repo://src/agent/routes.py
  - id: openwiki-source-21111ba1a1b36a68397d32eb
    resource: repo://src/agent/worker.py
  - id: openwiki-source-7a8056a569e5aa042e9ed392
    resource: repo://src/backend/lambda_handler.py
  - id: openwiki-source-a1f65ba664ac406028ea1382
    resource: repo://src/backend/main.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# System Overview and Runtime Topology

InsureCo Claims has two principal runtime parts: a FastAPI application that owns the system of record, and a LangGraph worker that decides claims. In Phase 2, the worker runs on the laptop; it does **not** run in AgentCore Runtime. AWS hosts the deployed application, Aurora data, and the optional AgentCore Gateway route. Phase 3 is planned to move agent orchestration to AgentCore Runtime.

## Runtime topology

```mermaid
flowchart LR
    Handler["Handler browser"] --> AppLocal["FastAPI app\nuvicorn or Lambda"]
    Worker["Agent worker\nLangGraph on laptop"] --> AppLocal
    Worker --> DirectCtx["Context layer\nin-process"]
    Worker --> DirectMem["Memory store\nin-process"]
    Worker --> Gateway["AgentCore Gateway\nMCP over HTTP"]
    Gateway --> AppAws["App target\nLambda Function URL"]
    Gateway --> ContextLambda["Context Lambda"]
    Gateway --> MemoryLambda["Memory Lambda"]
    AppLocal --> SQLite["SQLite\n.local"]
    AppAws --> AuroraApp["Aurora\napp schema"]
    Worker --> SQLiteAgent["SQLite checkpoints and memory\n.local"]
    Worker --> AuroraAgent["Aurora\nagent schema"]
    MemoryLambda --> AuroraAgent
```

This diagram shows the supported local and deployed placements. The worker selects either the direct branch or the Gateway branch when it starts; it does not switch routes per call or fall back to direct after a Gateway startup check fails.

## Owned systems and boundaries

### FastAPI application: system of record

`src/backend/` builds one FastAPI application with three application surfaces:

- `/agent` is the agent-facing surface. It serves claim operations, attempt and step records, run polling, finish/stop operations, and the OpenAPI document used to define the Gateway's app target.
- `/api` is the handler-facing surface. Session guards protect handler operations; health, sign-in, and sign-out are open as designed. The application also serves the built handler dashboard.
- The application owns claims, customers, policies, Decisions, Payments, runs, attempts, and steps. The worker records its lifecycle through `/agent`, so those records remain application state rather than trace-only state.

The app's single assembly point includes the agent router, handler API routers, and dashboard mount. Local FastAPI documentation is enabled only when the app is not deployed. See [Backend system of record](backend-system-of-record.md) for the data and API ownership details.

### Agent worker: orchestration and decision process

`src/agent/` owns the claim decision process. `insureco worker` polls `POST /agent/runs/next` about every 10 seconds; polling is also the run heartbeat. A taken run is dispatched to claim agents, and a heartbeat continues while the claims are processed. `insureco work CLM-xxxx` runs one named claim without a run.

Each claim has its own LangGraph execution. The harness starts or resumes an attempt, performs the security check and model/tool loop, records model calls and steps through the app, performs the payment path when appropriate, saves memory, and completes the attempt. The worker's shutdown marks running runs stopped; work already saved remains, and a later dispatch resumes the claims. This makes the app's attempt records and the worker's checkpoints complementary: the app is the operational record, while checkpoints support graph continuation.

The worker chooses its route once at startup. With `GATEWAY_URL` unset, it uses the direct route. With `GATEWAY_URL` set, startup obtains Cognito configuration and checks that the expected Gateway tools exist; failure exits rather than silently changing the security boundary. The worker therefore always remains the process that executes the claim graph, regardless of where its tools are hosted.

### Infrastructure and deployed AWS boundary

The CDK entry point creates three stacks:

- `insureco-account` contains account-level Transaction Search and budget resources.
- `insureco-dev-data` contains Aurora PostgreSQL and the role-specific database secrets.
- `insureco-dev-app` contains the app Lambda, Cognito client, Gateway, and the context and memory Lambda targets.

The deployed app is one arm64 Python 3.12 Lambda behind a public Function URL. The Function URL has no AWS authentication; the app's own guards enforce handler sessions and agent API keys. A Lambda copy loads the `insureco_app` database URL and the direct/Gateway agent keys from Secrets Manager on its first request, then Mangum passes events to FastAPI. The app connects to Aurora as `insureco_app` in the `app` schema.

The context target is a separate Lambda containing the context lookups. The memory target searches Aurora as the read-only `insureco_memory` role and uses the deployed memory configuration. The worker itself is not packaged into these Lambdas and is not an AgentCore Runtime workload in this phase. See [Local and deployed operation](../operations/local-and-deployed.md) and [Gateway and AWS](../integrations/gateway-and-aws.md) for deployment and operating procedures.

## The two request routes

### Direct route

The direct route is the all-local default and is also useful when the worker targets the deployed app without using the Gateway:

1. The worker calls the app over HTTP with `X-API-Key`.
2. Context lookups execute in the worker process.
3. Memory search executes in the worker process.
4. The worker's harness records attempts, steps, model calls, run polling, and payment operations through the app client.

The direct app client has six claim operations, including claim/policy reads, payout calculation, decision recording, and payment. App throttling is retried after 1, 2, 4, and 8 seconds; a throttle that outlasts those waits fails as a transient attempt error. Other app errors fail or are surfaced according to the operation's contract.

### AgentCore Gateway route

When `GATEWAY_URL` is set, model tools and payment calls use AgentCore Gateway over MCP streamable HTTP. Cognito client-credentials tokens are created per attempt and carry the claim and customer identifiers. The Gateway exposes three targets:

- `app`: the app's six agent operations plus the payment operation, using the Gateway agent key against the Function URL;
- `context`: the context Lambda's generated tool schema;
- `memory`: the memory Lambda's search operation.

The Gateway accepts only the configured Cognito client, runs a placeholder policy in `LOG_ONLY` mode, and emits Gateway traces. Each call carries the claim trace context. An app error returned through Gateway is converted back to the app status so direct and Gateway routes have the same failure boundary. A Gateway authorization refusal is delivered to the model as a refusal and a refused payment remains pending; an unreachable Gateway or a second rejected token fails the attempt. See [Agent runtime](agent-runtime.md) for the graph and route mechanics.

The worker's own lifecycle calls remain direct on both routes: starting/failing attempts, recording steps and model calls, polling and finishing/stopping runs, the harness's claim read, and the memory save. This split prevents the Gateway from becoming the owner of worker bookkeeping while still putting model tool calls and payment authorization behind the Gateway boundary.

## State, persistence, and lifecycle

Local operation uses SQLite files under `.local/`: the app uses its application database, while the worker uses SQLite checkpoint and memory stores (including `sqlite-vec`). The local context layer is in-process. There is no automatic migration path for an old local app database; a schema change requires reset and reseed as documented in the operating guide.

Deployed operation uses Aurora PostgreSQL. The app uses the `app` schema as `insureco_app`. The worker uses the `agent` schema as `insureco_agent` for LangGraph checkpoints and memory when `AGENT_DATABASE_URL` is set. Its connection pool is capped at four connections. The memory Lambda uses the read-only memory role. Worker/store setup is protected by a PostgreSQL advisory lock so concurrent worker starts do not perform setup at the same time.

`insureco reset --agent` clears worker checkpoints and memory only; it never drops the app's tables. Route choice and persistence configuration are environment-driven: `insureco env pull --env dev` supplies deployed API, database, Gateway, and Cognito settings, while `insureco env clear` restores the local direct setup. The deployed memory Lambda cannot see local SQLite memory, so a Gateway worker without `AGENT_DATABASE_URL` warns that its remote memory target will find nothing.

## Operational invariants and known limits

- The worker is always laptop-hosted in Phase 2; do not describe it as an AgentCore Runtime service.
- The app is the source of truth for claims and run/attempt records. Do not use traces as a replacement for handler-visible steps, costs, or decisions.
- A Gateway startup failure does not silently downgrade to direct calls.
- The Gateway policy is currently `LOG_ONLY`; it is not an enforced authorization policy. The intended Cedar rules are a future hardening point.
- The deployed load check did not reach 25 concurrent claim agents, and no throttling occurred during the recorded checks. The retry and Gateway translations for high-load 429/5xx paths are implemented, but their production behavior at that load remains unvalidated.
