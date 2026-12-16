---
type: failure-recovery
title: Retries, Restarts, Stops, and Failure Handling
description: Explains how claim work distinguishes transient, retryable, stopped, and terminal failures, including checkpoint resume, attempt handoff, run isolation, Gateway translation, and rate-limit backoff.
tags: [retries, failures, checkpoints, runs, gateway]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-d92c77278e2cd7a021c7d331
    resource: repo://src/agent/app.py
  - id: openwiki-source-ac58c39e138cde6bd2a2de86
    resource: repo://src/agent/claim_graph.py
  - id: openwiki-source-bf0adf56398643ff337da812
    resource: repo://src/agent/dispatcher.py
  - id: openwiki-source-d5af7c2a0a3251498b720a45
    resource: repo://src/agent/gateway.py
  - id: openwiki-source-8f260183dcea9f2fef26606f
    resource: repo://src/agent/harness.py
  - id: openwiki-source-8cbd8915a9c58eb2cde5b246
    resource: repo://src/agent/routes.py
  - id: openwiki-source-21111ba1a1b36a68397d32eb
    resource: repo://src/agent/worker.py
  - id: openwiki-source-8def3d8dece39d0ebbd369c2
    resource: repo://src/backend/attempts.py
  - id: openwiki-source-27be4d8113dfd7c0903c6cf9
    resource: repo://src/backend/runs.py
  - id: openwiki-source-3e4777007e97cd3b7f28238b
    resource: repo://tests/agent/test_app_failures.py
  - id: openwiki-source-7a5563b95c35c9d107687602
    resource: repo://tests/agent/test_claim_graph.py
  - id: openwiki-source-364655f148266f68bd367f85
    resource: repo://tests/agent/test_worker.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Retries, Restarts, Stops, and Failure Handling

A run is a dispatcher over independent claim agents. A failure in one claim becomes that claim's report; it does not abort sibling claims or prevent the run from being finished. The worker can therefore finish a dispatch or evaluation with a mixture of decisions, claims left in progress, and claims handed to a handler. Run and attempt persistence are described in [State and persistence](../architecture/state-and-persistence.md), while the normal per-claim lifecycle is in [Claim runs](./claim-run.md).

## Failure paths at a glance

```mermaid
flowchart TD
    A["Claim work starts or resumes"] --> B{"Failure kind"}
    B -->|"Transient or retryable"| C["Wait with backoff or worker retry"]
    C --> D{"Retry budget remains"}
    D -->|"Yes"| E["Resume same open attempt from checkpoint"]
    E --> A
    D -->|"No"| F["Leave attempt unclosed"]
    F --> G["Next dispatch can resume it"]
    B -->|"Stopped run"| H["Leave progress in place"]
    H --> G
    B -->|"Non-transient claim failure"| I["Close current attempt as failed"]
    I --> J{"First failure?"}
    J -->|"Yes"| K["Start a new attempt from the beginning"]
    K --> A
    J -->|"No"| L["Leave claim for a handler"]
    B -->|"Terminal or Gateway startup failure"| M["Report failure without stopping sibling claims"]
```

This diagram distinguishes continuing the same attempt after a transient problem from restarting after a non-transient problem. A stopped run is resumable, but the stopped run itself is not allowed to continue working until a later run takes the claim.

## What is transient, and what is retried

The agent treats app rate limits, model rate limits and timeouts, OpenAI rate limits/timeouts/connection errors, and HTTP transport errors as transient. A transient exception is re-raised rather than converted into an attempt failure, so the checkpoint and the open backend attempt remain available. This classification is shared by the harness and dispatcher (`agent.harness.TRANSIENT`).

There are two retry layers:

- **Request backoff.** Every app or Gateway call is wrapped by `waited_out`. HTTP 429 responses are translated to `AppRateLimited`, then retried after 1, 2, 4, and 8 seconds, with one final send after those waits. A 429 that still fails is propagated as transient. The Gateway parses an app error embedded in its MCP error text and uses the same backoff; an unrelated Gateway error becomes a target error instead.
- **Claim/run retry.** The dispatcher uses a LangGraph `RetryPolicy` with three attempts, a 10-second initial interval, and transient-only retrying. Thus a rate-limited or timed-out claim is retried by the worker, but it continues from the last synchronously saved graph checkpoint rather than repeating completed nodes. When those retries are exhausted, the claim is reported as “left for the next dispatch” (or “left in progress” for an evaluation), and the run can finish.

The security check has a narrower local retry: an unreadable structured security-check response is retried up to three times. Other security-check failures follow the normal claim failure handling; they are not silently treated as transient.

## Checkpoints and resumption

`Harness.work` opens an attempt through `POST /agent/claims/{claim_id}/start`. If an unclosed attempt exists, the backend resumes it and updates its trace and run association; otherwise it opens the next numbered attempt. The graph uses a thread derived from claim id, attempt id, and the UTC start time, and invokes with synchronous durability. Each graph node can therefore leave durable progress before a later transient error.

On resume, the graph state is inspected before deciding how to settle the claim. If the app already holds a Decision but the worker stopped between recording that Decision and advancing its graph, the harness updates the checkpoint as though the tool node had just completed and carries on to payment, memory, and reporting. This prevents a decided claim from being marked failed merely because the worker stopped at that boundary. Model-call usage and cost are added to the still-open attempt as calls complete.

The backend guards attempt mutations with an unclosed-state condition. A retry or race cannot close the same attempt twice. A stopped run's unclosed attempt is rejected while that run is stopped; the next dispatch can start/resume it, and the attempt id remains the same. A worker shutdown marks running runs stopped, while heartbeat staleness over 60 seconds also marks active runs stopped, so a dead worker cannot block future work.

## Non-transient failures and the two-failure handoff

A non-transient error inside claim execution is converted into an attempt failure: the harness records an `attempt_failed` step and calls `fail_claim`, which closes the open attempt as failed. The dispatcher then hands that claim over once more. The second pass is a **new attempt from the beginning**, not a continuation of the failed graph checkpoint. This is the two-failure rule:

1. The first ordinary failure closes attempt 1 and permits a clean attempt 2.
2. If attempt 2 also fails, it is closed and the claim is left for a handler. It is not automatically tried again by later dispatches.

A claim that has failed twice is excluded from new dispatch selection. A transient error between these passes does not consume an additional non-transient failure: it may send the current pass through the dispatcher retry policy, but the handoff counter advances only when `Outcome.failed` is returned. If the second pass records a Decision before a later error, the Decision wins: the claim is reported as decided and is not closed as failed.

The dispatcher fans claims out independently, up to the run's configured `claim_agents` concurrency. It gathers one report per claim and calls `finish_run` after all branches return. Even an empty run is finished. This isolation is why one bad claim does not stop good claims from being decided.

## Stopped runs and worker control

A run can be stopped explicitly, by worker shutdown or signal handling, or by stale-heartbeat cleanup. When an in-flight app call says the run is no longer running, the harness returns a stopped outcome and leaves the attempt unclosed; it does not call `fail_claim`. A later dispatch resumes the saved attempt once the backend associates it with the new running run.

The worker keeps the run heartbeat fresh in a side thread while claims are worked. Heartbeat errors are logged without stopping claim execution. Its serve loop catches app errors while polling and continues polling. On Ctrl-C or SIGTERM it stops the run, flushes traces, and exits; progress already checkpointed is available to the next dispatch.

## App and Gateway error translation

The direct route calls the app with `X-API-Key`. Any non-success response becomes an `AppError` containing the HTTP status and a plain detail sentence; status 429 is the transient `AppRateLimited` subtype. A 409 whose detail contains `isn't running` is recognized as `run_stopped`. Other app 4xx errors are terminal for the current claim operation. A 5xx is re-raised by the harness rather than translated into a model-level target error; when it occurs during an open claim graph it becomes that attempt's ordinary failure, while a 5xx during attempt startup is reported without an attempt. Neither case is classified as a transient retry by `agent.harness.TRANSIENT`.

The optional Gateway route exposes the app, context, memory, and payment operations as MCP tools. It sends an attempt-specific Cognito token containing the claim and customer, renews the token once after `Unauthorized`, and raises `GatewayFailed` if a fresh token is also rejected or the response is not JSON. Gateway policy refusals are `GatewayRefused` and are visible to the claim graph: for example, a refused payment is recorded as a refusal and remains pending while the Decision is retained. Other target errors are passed to the model as target failures.

Gateway startup is a hard boundary. If `GATEWAY_URL` is set, startup checks credentials and verifies that every required tool is advertised. A missing setting, failed check, or missing tool causes `GatewayFailed`; the worker exits with “The Gateway route can't start” and **does not fall back to the direct route**. Direct routing is selected only when `GATEWAY_URL` is unset. See [Gateway and AWS](../integrations/gateway-and-aws.md) for deployment-side details.

## Operational expectations and focused tests

For a rate-limit incident, expect exponential request waits first, then approximately 10- and 20-second claim retry intervals from the dispatcher (in addition to any model-client retries). If the problem persists, the run can finish while the claim remains unclosed for a later dispatch; it is not a failed-twice handoff.

The focused tests in `tests/agent/test_app_failures.py` cover direct and Gateway 429 translation, checkpoint carry-on, exhausted retry behavior, app 500 handling, and the fact that a Gateway route never silently becomes direct. `tests/agent/test_worker.py` covers the two-failure handoff, sibling-claim isolation, stopped-run resumption, heartbeat, and worker shutdown. `tests/agent/test_claim_graph.py` covers the three security-check retries and recovery when a Decision was recorded immediately before a stop. Backend invariants for one active run, stale/stopped runs, dispatch eligibility, and evaluation copies are covered in `tests/backend/test_runs.py`.
