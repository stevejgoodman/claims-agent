---
type: validation guide
title: Testing, Evaluation, and Observability
description: Maps automated tests, static checks, infrastructure assertions, evaluation metrics, traces, and deployed live checks to the behaviors they establish. Highlights the boundaries that local and CI validation do not prove, including real model, AWS, load, and policy behavior.
tags: [testing, evaluation, observability, coverage, infrastructure]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-6f387ddab8b24a767188b3d0
    resource: repo://dashboard/src/pages/Claim.test.tsx
  - id: openwiki-source-b5aed849696e4c00261f6cfa
    resource: repo://dashboard/src/pages/Queue.test.tsx
  - id: openwiki-source-fb45529fa7308c451b36f591
    resource: repo://docs/STATUS.md
  - id: openwiki-source-012f2c78e3b1446dfc35803f
    resource: repo://Makefile
  - id: openwiki-source-05ccef8d4cf1698187f20464
    resource: repo://pyproject.toml
  - id: openwiki-source-7a5563b95c35c9d107687602
    resource: repo://tests/agent/test_claim_graph.py
  - id: openwiki-source-e2649cb61ae70e9d125acae8
    resource: repo://tests/backend/test_lambda_handler.py
  - id: openwiki-source-fc03285f9e794da0677dc000
    resource: repo://tests/backend/test_runs.py
  - id: openwiki-source-1068daa9c294ff29f9524252
    resource: repo://tests/context_layer/test_files.py
  - id: openwiki-source-4f2e654de92a15137307722b
    resource: repo://tests/evals/test_checks.py
  - id: openwiki-source-2dfac86d73070a1571291fd6
    resource: repo://tests/evals/test_metrics.py
  - id: openwiki-source-4afad2bd21976bdb796ecf3f
    resource: repo://tests/evals/test_scoring.py
  - id: openwiki-source-85b80226ad0da3f2552a41ec
    resource: repo://tests/infra/test_gateway.py
  - id: openwiki-source-c9bc2e74bf5ee7bb0064ca77
    resource: repo://tests/memory_store/test_store.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Testing, Evaluation, and Observability

Validation is layered rather than represented by one green test command. Python unit and integration tests exercise the claim agent, app, context layer, memory store, and run lifecycle with fakes and local persistence. Dashboard tests exercise handler-visible states and interactions. Evaluation checks judge decisions and explanations against labeled data. CDK assertions verify the deployed shape before deployment, while live checks validate selected end-to-end behavior in `dev`.

The repository's normal gate is `make check`. It runs Ruff linting and formatting checks, `ty`, pytest with coverage, dashboard ESLint/Prettier/TypeScript/Vitest, and strict CDK synthesis with `-c bundle=skip`. It uses `uv run --no-env-file`, disables DeepEval dotenv loading and telemetry, and deliberately avoids network-dependent live behavior. Coverage is required to be at least 80 percent (`fail_under = 80`).

## What the validation layers prove

| Layer | Entrypoint and focus | Evidence of behavior | Important non-proof |
|---|---|---|---|
| Python unit/integration | `pytest` under `tests/` | Business rules, tool sequencing, claim-agent persistence, retries/resumption, API/run lifecycle, Lambda adapter behavior, context-file contracts, and memory isolation | Does not prove a real model's tool choices, provider responses, or AWS service semantics unless a specifically marked test does so |
| Dashboard component/integration | `cd dashboard && npm test` | Loading, error, authentication, queue/run status, polling, claim attempts, sign-off, evaluation-copy navigation, and rendered context | Does not prove a browser/server deployment, real API, CSS/layout, or a live handler session |
| Static and format checks | `ruff`, `ruff format --check`, `ty`, dashboard lint/format/typecheck | Style, selected correctness hazards, formatting, and Python/TypeScript type consistency | Type and lint success is not behavioral or integration proof |
| Evaluation checks and metrics | `tests/evals/test_checks.py`, `test_metrics.py`, `test_scoring.py` | Deterministic rule violations, tool order, payout agreement, unwanted calls, stability, retrieval precision, citations, faithfulness/consistency case construction, and labeled scoring | Offline metric tests do not show that a live model will achieve those scores |
| Infrastructure assertions | `tests/infra/test_gateway.py` plus strict `cdk synth` | Cognito authorization, Gateway targets/credentials/policy mode, Lambda role boundaries, logs/traces, X-Ray, and stack outputs | Synth/assertions do not prove deployment success, IAM evaluation in AWS, actual Gateway routing, or emitted trace contents |
| Live checks | `docs/plans/PLAN_6.md` and deployed `dev` checks | Selected real-model Gateway work, dispatch/evaluation runs, direct-vs-Gateway comparison, sign-off, and observed Gateway policy spans | Cost money and remain sample-based; they did not reach 25-agent load, trigger throttling, or prove assumed 429/5xx Gateway text behavior |

Pytest's default marker expression excludes both `eval` and `aurora` (`-m 'not eval and not aurora'`). This keeps the ordinary gate offline and avoids live LLM charges and reads from deployed Aurora. Run those markers intentionally, with their required credentials and environment, when validating the corresponding boundary.

## Validation flow

```mermaid
flowchart TD
    SourceTests["Unit and integration tests"] --> EvalChecks["Evaluation checks and scoring"]
    SourceTests --> DashboardTests["Dashboard tests"]
    SourceTests --> Coverage["Coverage at least 80 percent"]
    InfraTests["CDK assertions"] --> Synth["Strict CDK synth"]
    EvalChecks --> LocalGate["make check"]
    DashboardTests --> LocalGate
    Coverage --> LocalGate
    Synth --> LocalGate
    LocalGate --> Deploy["Deployed dev stack"]
    Deploy --> LiveChecks["Real model and AWS live checks"]
    Deploy --> TraceReview["CloudWatch and X-Ray trace review"]
```

This shows the relationship, not a claim that `make check` runs live checks: the gate is intentionally local/offline, and the deployed checks are a separate, costly layer.

## Source behavior covered by tests

### Claim-agent lifecycle and persistence

`tests/agent/test_claim_graph.py` is the most useful executable description of the agent's invariants. It verifies that a security referral does not reach the claim-agent model or memory, an approval pays and is remembered, an over-limit approval is held rather than refused, a decline has no payment, and evaluation copies do not write memory. It also checks token/cost accumulation, failure when a model stops without a decision, three attempts at an unreadable security check, and resumption after a model rate limit without repeating steps.

The same suite verifies the externally visible reply: a completed approval, held approval, decline, security referral, and evaluation copy all end with an appropriate claim-agent message. A decision recorded immediately before a stop is treated as completed and paid rather than failed. These are stronger guarantees than checking only the final database row because they cover attempt state, ordered step records, payment state, memory, and graph output together.

### Runs, dispatches, and worker liveness

`tests/backend/test_runs.py` covers the run owner and its boundaries. Dispatches take waiting claims in deterministic order and exclude decided, held, exhausted, and evaluation-copy claims. Evaluations create ordered `-E<run_id>` copies that are not placed in the ordinary queue. Inputs outside 1–25 claim agents are rejected. Only one requested/running run is allowed, including a database-level unique-index race; finished and stopped runs do not block a new start.

The tests also cover the worker heartbeat contract: dispatch/evaluation are rejected when the worker is offline, a worker seen 29 seconds ago is online, stale runs are stopped at the next start, and polling records the selected direct or Gateway route. This is the basis for the queue's “worker online/offline” and run-status display; it is not proof that a real worker remains healthy under process, network, or database failure.

### App boundary, context, and memory

`tests/backend/test_lambda_handler.py` verifies the Lambda adapter reads deployed secrets once, installs the database TLS bundle, passes the direct and Gateway keys into the app environment, keeps FastAPI docs off behind the Function URL, rejects an empty required secret, and does not import packages omitted from the Lambda zip. `tests/context_layer/test_files.py` checks known-term/record/plan/rule lookups, refusal of unknown inputs, source metadata, document search, section parsing, and the absence of front matter in returned sections.

`tests/memory_store/test_store.py` verifies customer namespaces, exclusion of the current claim, replacement on duplicate claim saves, no cross-customer results, the persisted decision/payout summary, Postgres index configuration, and read-only searches with `refresh_ttl=False`. This last property matters operationally because the deployed `insureco_memory` role is read-only. The tests use deterministic embeddings and local SQLite; the Aurora path is a separate marked boundary.

### Handler-facing behavior

The dashboard suites use stubbed fetches and fixtures to test the states a handler must be able to understand. `Claim.test.tsx` covers loading and 404s, undecided claims, calculation and payment display, permitted and forbidden sign-off, ordered/latest versus earlier attempts, source/context display, evaluation-copy links and sign-off suppression, and polling until a run finishes. `Queue.test.tsx` covers queue places, errors and 401 redirect, worker liveness and route display, allowed claim-agent counts, refused starts, active-run disabling, and two-second polling that stops when the run finishes.

These tests validate the UI's interpretation of API contracts; they do not replace backend authorization tests or a browser test against a built dashboard.

## Evaluation and scoring

The evaluation code has two distinct responsibilities:

1. **Deterministic checks** in `evals/checks.py` identify business-rule violations, invalid tool sequences, payout mismatches, unwanted tool calls, decision/payout instability, retrieval precision, whether needed memory was searched, and grounded policy citations. The tests deliberately exercise both clean and violating cases, including the rule that an over-limit agent payout is compared with the handler's payment rather than blanket-rejected.
2. **Metrics and labeled scoring** in `evals/metrics.py` and `evals/scoring.py` turn those checks into DeepEval cases and application scores. Tests verify metric success/failure reasons, citation and faithfulness context construction, consistency output, dollar tolerance in `is_right`, mistake costs, memory-fact applicability, and perfect Cohen's kappa.

An evaluation run creates copies of labeled claims, so it can measure the agent without changing the live queue or customer memory. The application stores its measures beside the handler decisions. The score is therefore evidence about the selected labeled set and run configuration, not a universal correctness guarantee.

To run expensive live LLM evaluations intentionally, use `pytest -m eval`; the marker is explicitly documented as costing money. The ordinary pytest command excludes it. The same caution applies to `pytest -m aurora`, which requires `MEMORY_DATABASE_URL` and reads the deployed memory store.

## Infrastructure, traces, and live evidence

`tests/infra/test_gateway.py` uses synthesized templates to assert that only the intended Cognito client can obtain Gateway tokens; the Gateway uses MCP, DEBUG errors, disabled semantic search, and `LOG_ONLY` policy mode. It verifies the app's six operations and bare `X-API-Key` credential, the context and memory Lambda targets, least-privilege invocation/secret access, seven-day log retention, application and Gateway X-Ray configuration, the placeholder Cedar rules, and the Gateway URL output. These assertions are valuable change safeguards, but they stop at the CloudFormation model.

`make check` runs `npx cdk synth --strict --quiet -c env=dev -c bundle=skip` with an empty AWS configuration. Skipping the bundle makes synthesis deterministic and avoids packaging the application; it does not validate the produced zip. Deployments, secret population, Aurora initialization, Cognito token acquisition, Gateway target behavior, and permissions need an explicit deployed check. See [Gateway and AWS integrations](../integrations/gateway-and-aws.md) and [local and deployed operations](../operations/local-and-deployed.md) for those boundaries.

When observability is enabled, the worker is started through `opentelemetry-instrument`; its LangChain/LangGraph spans are sent through ADOT, with the worker disabling ADOT's duplicate `aws_langchain` instrumentation. The claim graph's `claim_agent` span carries the attempt session and final report. Gateway and Lambda tracing use X-Ray, allowing the live checks to inspect Gateway spans. Trace review proves what was emitted and recorded for that execution; it does not prove that every possible failure path will emit a useful trace. Late model-call spans can hit OpenTelemetry's 128-attribute limit and lose older attributes such as `input.value`.

The Phase 2 live checks in `docs/STATUS.md` provide the strongest current evidence: a Gateway `insureco work`, a dispatch summary, direct/Gateway comparison, a set-B switch-over score, handler sign-off, and Gateway policy-span review. The status explicitly records the gaps: the nominal N=25 dispatch was actually run with two claim agents, no test caused throttling, and the Gateway's assumed handling of app 429/5xx responses and throttled Lambda targets remains unproven. Real model and AWS checks also incur OpenRouter/AWS cost.

## Practical validation checklist

- Use `make check` for the reproducible local gate; do not expect it to read `.env`, contact AWS, or run live models.
- For a claim-agent change, run focused `tests/agent/test_claim_graph.py`, relevant backend tests, then the full gate; inspect attempt steps, payment state, memory behavior, and final reply rather than only a score.
- For API/run changes, run `tests/backend/test_runs.py` and the relevant dashboard suite; preserve the one-active-run, heartbeat, evaluation-copy, and 1–25-agent invariants.
- For Gateway or CDK changes, run `tests/infra/test_gateway.py` and strict synth, then perform a deliberately scoped deployed check if the change crosses AWS behavior.
- For scoring changes, run the offline eval tests first, then label the dataset, metric, route, model, and cost when running `pytest -m eval` or a live evaluation.
- For memory/Aurora changes, run local store tests and only then the marked `aurora` check with a disposable or explicitly intended deployed database.
- Treat coverage as a floor, not a completeness score: untested real-provider behavior, concurrency/load, deployment wiring, and live trace semantics remain operational validation work.

For the end-to-end claim lifecycle and recovery semantics, see [Claim run](../workflows/claim-run.md) and [Failure recovery](../workflows/failure-recovery.md).
