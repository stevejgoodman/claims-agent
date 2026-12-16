---
type: system architecture
title: Backend System of Record and Public Surfaces
description: The FastAPI application is the transactional system of record for claims, agent work, handler sessions, decisions, payments, and runs. This page maps its `/agent` and `/api` boundaries, dashboard serving, authorization, persistence, and payout invariants.
tags: [backend, fastapi, claims, authorization, database]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-365606f9a00690187caa1ff1
    resource: repo://dashboard/src/api.ts
  - id: openwiki-source-6d51e49e4521c1ae2c508a4c
    resource: repo://dashboard/src/App.tsx
  - id: openwiki-source-e12b9e1760b230760b0127b4
    resource: repo://src/backend/agent_key.py
  - id: openwiki-source-5c607ab98f93d5404c6fd514
    resource: repo://src/backend/agent_routes.py
  - id: openwiki-source-afa6f4007819c229afe6c9c6
    resource: repo://src/backend/api_routes.py
  - id: openwiki-source-8def3d8dece39d0ebbd369c2
    resource: repo://src/backend/attempts.py
  - id: openwiki-source-43710f8c0664e1c472d1f8e2
    resource: repo://src/backend/calculations.py
  - id: openwiki-source-b1c85119a9cd0981483665ee
    resource: repo://src/backend/dashboard.py
  - id: openwiki-source-cba3bffb6e2ef1d0916c05b9
    resource: repo://src/backend/database.py
  - id: openwiki-source-eee138829c083c46978ac251
    resource: repo://src/backend/decisions.py
  - id: openwiki-source-4bc0742719f18e19fc60e42e
    resource: repo://src/backend/dependencies.py
  - id: openwiki-source-b8ab8a354fa2c7a5b3547415
    resource: repo://src/backend/handler_guard.py
  - id: openwiki-source-7a8056a569e5aa042e9ed392
    resource: repo://src/backend/lambda_handler.py
  - id: openwiki-source-a1f65ba664ac406028ea1382
    resource: repo://src/backend/main.py
  - id: openwiki-source-afb6af61c3bf602656592b83
    resource: repo://src/backend/payout.py
  - id: openwiki-source-27be4d8113dfd7c0903c6cf9
    resource: repo://src/backend/runs.py
  - id: openwiki-source-fc372eafc63406ed8fd1782f
    resource: repo://tests/backend/test_decisions.py
  - id: openwiki-source-e9c2ccbe807d289f9536c380
    resource: repo://tests/backend/test_guards.py
  - id: openwiki-source-7100a99070115ab9ca85a244
    resource: repo://tests/backend/test_payout.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Backend System of Record and Public Surfaces

The backend is the authoritative owner of claim state. It exposes two deliberately separate HTTP surfaces:

- **`/agent`** is the claim-agent and worker API. Every route requires an `X-API-Key`; the caller supplies a claim identifier and the backend derives the policy, customer, claim attempt, and current records from the database.
- **`/api`** is the handler dashboard API. Reads and authentication endpoints are selectively open, while handler operations require a signed-in session cookie. Unsafe requests also pass an Origin check.

The deployed Lambda is reached through a Function URL. **That Function URL has no AWS authentication relied on by this application**: access control is enforced by the app's own agent-key, session, Origin, and role guards. The agent key is an API credential for `/agent`, not a handler session.

## Boundary and request flow

```mermaid
flowchart TD
    Browser["Dashboard browser"] --> Pages["FastAPI serves dashboard dist"]
    Browser --> API["/api handler API"]
    Agent["Claim agent or worker"] --> AgentAPI["/agent API"]
    URL["Lambda Function URL"] --> Mangum["Mangum adapter"]
    Mangum --> App["FastAPI app"]
    Pages --> App
    API --> App
    AgentAPI --> App
    AgentAPI --> Key["X-API-Key guard"]
    API --> Session["Session and Origin guards"]
    Key --> Tx["Request transaction"]
    Session --> Tx
    Tx --> DB[("Postgres app schema or local SQLite")]
```

*The public entrypoints converge on FastAPI, but the two application surfaces use different credentials before sharing a request-scoped database transaction.*

`make_app()` registers the agent router, the open `/api` router, the guarded `/api` router, and finally the dashboard mount. FastAPI's documentation and OpenAPI endpoints exist locally, but are disabled when `deployed()` is true. Lambda loads the database URL and both agent keys from Secrets Manager once per execution environment, then Mangum translates requests to the app.

## Agent surface: controlled claim work

The router prefix is `/agent` and its dependency applies the agent-key guard to every route. The application accepts two independently configured keys—`AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY`—with the same rights, identifying the direct and Gateway routes. Keys are compared in constant time on each request. A missing or invalid key gets a 401; no handler cookie is involved.

The claim-agent operations are intentionally stateful rather than a generic CRUD API:

| Area | Operations and ownership |
| --- | --- |
| Context | `GET /claims/{claim_id}`, `/policy`, and `/history` read the claim, policy, and prior customer claims; reading a claim also opens/resumes the claim's open attempt as required by the work lifecycle. |
| Payout and decision | `POST /claims/{claim_id}/payout` computes and persists an attempt-scoped Calculation. `/decision` records the one Decision. `/payment` settles its Payment. |
| Attempt telemetry | `/start`, `/fail`, `/model-calls`, and `/steps` create/resume or close an Attempt, accumulate model usage, and record idempotent step evidence. |
| Worker control | `POST /runs/next` records the worker heartbeat and atomically takes the oldest requested run; `/runs/{run_id}/finish` stores a dispatch summary or evaluation measures; `/runs/stop` stops running work. |
| Integration description | `/agent/openapi.json` produces the Gateway-facing OpenAPI document. |

A run may be a dispatch of queue claims or an evaluation over labeled claims. Only one run can be requested or running at a time. Stale active runs (heartbeat older than 60 seconds) are stopped before a new request; a worker must be online. Evaluation work uses copies of source claims, with IDs such as `original-E{run_id}`, so evaluation decisions do not mutate the original claim.

```mermaid
sequenceDiagram
    participant W as Agent worker
    participant A as Agent API
    participant D as Database transaction
    W->>A: POST /runs/next with X-API-Key
    A->>D: heartbeat and take oldest requested run
    D-->>A: run and ordered claim IDs
    A-->>W: run assignment or 204
    W->>A: POST /claims/id/start
    A->>D: open or resume one unclosed Attempt
    W->>A: POST /claims/id/payout
    A->>D: persist latest Calculation
    W->>A: POST /claims/id/decision
    A->>D: validate Calculation and persist Decision
    W->>A: POST /claims/id/payment
    A->>D: settle Payment and close Attempt
    W->>A: POST /runs/id/finish
    A->>D: finish run and persist summary or measures
```

*The normal worker lifecycle records every consequential stage in the same system of record.*

## Handler surface and dashboard

The dashboard is a React single-page application. `App.tsx` leaves `/sign-in` public and places queue, dispatch, scoreboard, settings, claim, and evaluation pages behind `RequireHandler`. `dashboard/src/api.ts` calls same-origin `/api` paths with credentials, reports 401 responses to the session UI, and treats 204 as an empty response.

The backend serves the built `dashboard/dist` at the application root when `index.html` exists. It serves assets and real files safely beneath the distribution root, falls back to `index.html` for client-side page routes, and never lets the catch-all turn an unknown `/api` or `/agent` path into a dashboard page. The mount is last so registered API routes win.

The `/api` route groups are:

- **Open routes:** `GET /health`, `POST /sign-in`, and `POST /sign-out`. Sign-in verifies the handler's password, records failed attempts when incorrect, and sets an HttpOnly, SameSite=Lax `session` cookie on success. A session token is random and lasts 12 hours; only its SHA-256 hash is stored, and sessions are not extended by use.
- **Signed-in routes:** `/me`, queue and run views, dispatch/evaluation requests, claim pages, settings, and sign-off. The session dependency resolves the handler from the cookie and returns 401 when absent or expired.
- **Higher privilege:** sign-off of a held payment and changing the approval limit additionally require `can_sign_off_over_limit`. The guard reads the current approval limit and returns 403 otherwise.

Unsafe `/api` methods (`POST`, `PUT`, `PATCH`, and `DELETE`) require a same-origin Origin. Locally the allowed origins come from `APP_ORIGINS`; when deployed, the required origin is `https://` plus the request Host. Safe reads do not require an Origin. The focused guard tests assert that every route has exactly the intended guard, that agent keys do not authenticate handler routes, and that the deployed Origin must be HTTPS and match the Host.

## Records and relationships

The core records are relational, with JSON used for document-like claim content and computed summaries. Foreign keys and uniqueness constraints make the database enforce important ownership boundaries.

```mermaid
erDiagram
    CUSTOMER ||--o{ POLICY : owns
    CUSTOMER ||--o{ CLAIM : files
    POLICY ||--o{ CLAIM : covers
    CLAIM ||--o{ ATTEMPT : has
    ATTEMPT ||--o{ CALCULATION : produces
    CLAIM ||--o| DECISION : receives
    CLAIM ||--o| PAYMENT : creates
    HANDLER ||--o{ RUN : starts
    RUN ||--o{ RUN_CLAIM : orders
    CLAIM ||--o{ RUN_CLAIM : assigned
    RUN ||--o{ CLAIM : evaluates_as_copy
    ATTEMPT ||--o{ STEP : records
    HANDLER ||--o{ SESSION : opens
```

*The database relationships behind the public response models; a Decision and Payment are each at most one per claim.*

Notable constraints include one unclosed Attempt per claim, one active requested/running Run, one Decision per claim, one Payment per claim, unique attempt numbers per claim, and unique step IDs. Evaluation copies retain a `source_claim_id` and belong to their evaluation run. Money columns use cents at two decimal places (model-call cost has greater precision), and timestamps are normalized to UTC on read.

## Decision, payout, and payment invariants

A claim cannot be decided twice. Recording a Decision requires an open Attempt and validates the request against claims-manual section 14. An approval must have a positive payout equal to the **latest Calculation in the same Attempt**; a stale calculation from an earlier failed attempt does not qualify. Declines and referrals require a zero payout, have no Payment, and close the Attempt immediately. An approval stores the Calculation reference and creates the claim's single Payment in `pending` state.

Payout calculation is deterministic and line-oriented. It excludes cash from ordinary lines and caps total cash at $100, applies plan/add-on per-item and special hotel/meal limits, subtracts payments or refunds from others, applies applicable deductibles, caps the benefit (and trip benefits by trip cost), floors negative results at zero, and rounds to cents. `needs_sign_off` is true only when the total is over the configured approval limit. The payout tests cover these caps, deductions, trip-cost limit, zero floor, cent rounding, and the strict over-limit boundary.

Payment settlement requires the exact approved amount. A pending Payment at or below the approval limit becomes `paid`; one above it becomes `held` for sign-off. The Attempt closes when payment is paid or held. Settlement is a conditional update from `pending`, so retries and races cannot pay twice; repeated calls return an “Already paid/held” result without changing state. A handler with the extra capability can sign off a held original claim, recording handler and time and transitioning it to paid. Evaluation copies cannot be signed off.

## Transaction and failure behavior

Every FastAPI request that depends on `Database` runs inside one SQLAlchemy transaction and is committed before the response is sent. Exceptions roll it back. This matters for multi-write operations such as recording an approval and opening its Payment, stopping stale runs before refusing a new run, or finishing a run and writing its summary/measures. Small conflict-sensitive writes use nested transactions/savepoints so a uniqueness conflict can be translated into a useful 409 without losing the surrounding request's work.

With `DATABASE_URL`, the app uses Postgres in schema `app`; without it, local development uses `.local/app.db`. Deployed processes use a `NullPool` and open a connection per request. Local SQLite enables foreign keys and WAL mode, explicitly begins transactions, and serializes requests with a 60-second process lock because SQLite permits only one writer. The database engine is cached per process, but Lambda's adapter and secrets are cached only for that warm execution environment.

The backend's focused tests are architectural safeguards rather than only endpoint examples: `test_guards.py` walks every route for exactly one authorization boundary and tests Origin behavior; `test_decisions.py` verifies same-attempt Calculation validation, one-time decisions, attempt closure, payment hold/paid transitions, exact amounts, and idempotent retries; `test_payout.py` verifies the policy arithmetic and sign-off boundary. These tests are the safest starting point when extending a surface or changing a state transition.

## Related pages

- [Claims, decisions, and payments](../concepts/claims-decisions-and-payments.md) — domain meaning and lifecycle.
- [Gateway and AWS](../integrations/gateway-and-aws.md) — deployment and Gateway boundaries.
- [Claim run](../workflows/claim-run.md) — worker and run workflow.
- [Handler sign-in and sign-off](../workflows/handler-sign-in-and-sign-off.md) — dashboard authentication and approval escalation.
