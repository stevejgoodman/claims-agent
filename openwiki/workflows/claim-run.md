---
type: workflow
title: Dispatch, Evaluation, and Claim Run Workflow
description: How handler requests become a single claimed run, how the worker fans it out to bounded claim agents, and how dispatches or evaluations finish. Covers ordering, evaluation isolation, heartbeats, retries, and model-free outcomes.
tags: [runs, dispatch, evaluation, claims, worker, concurrency]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-bf0adf56398643ff337da812
    resource: repo://src/agent/dispatcher.py
  - id: openwiki-source-21111ba1a1b36a68397d32eb
    resource: repo://src/agent/worker.py
  - id: openwiki-source-8fe6286cbf87622b5f2eb4df
    resource: repo://src/backend/api_models.py
  - id: openwiki-source-9a3408cc08cb2bf98574d61c
    resource: repo://src/backend/enums.py
  - id: openwiki-source-27be4d8113dfd7c0903c6cf9
    resource: repo://src/backend/runs.py
  - id: openwiki-source-9df8752a1675cab6e10b4b31
    resource: repo://src/backend/scores.py
  - id: openwiki-source-dddaca31df86cb03f0e4fa35
    resource: repo://src/backend/summaries.py
  - id: openwiki-source-8bcac6da0136e621f4b083d0
    resource: repo://src/backend/worker.py
  - id: openwiki-source-364655f148266f68bd367f85
    resource: repo://tests/agent/test_worker.py
  - id: openwiki-source-fc03285f9e794da0677dc000
    resource: repo://tests/backend/test_runs.py
  - id: openwiki-source-4afad2bd21976bdb796ecf3f
    resource: repo://tests/evals/test_scoring.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Dispatch, Evaluation, and Claim Run Workflow

A **run** is the unit that takes claims from a handler request through agent work to a persisted outcome. There are two kinds:

- A **dispatch** works queue claims that are waiting or in progress. It does not take completed, held, or handler-left claims, and it works the selected claims oldest-first (submission date, then claim ID).
- An **evaluation** works copies of a labeled set. The original claims and the live queue remain untouched; each copy records its `source_claim_id` and belongs to the evaluation run.

Both kinds use the same no-model dispatcher. The dispatcher selects the run's already-recorded claim IDs, fans them out to claim-agent executions, and finishes only after all fan-out branches return. The agent model is used inside each claim's work, not to choose claims or produce the final run summary/score.

## Requesting a run

The authenticated API exposes `POST /api/dispatches` and `POST /api/evaluations`. Both requests include `claim_agents`, constrained by validation to **1 through 25 inclusive**. Evaluation requests also identify a labeled set and whether to use its tiny subset; a security labeled set cannot request a tiny subset.

Before either request is accepted, the backend:

1. stops active runs whose heartbeat is more than 60 seconds old;
2. rejects the request if another requested or running run remains active;
3. rejects it if the worker has not polled within the worker-online window (30 seconds); and
4. inserts a `requested` run and records its claim IDs in work order.

The one-active-run invariant is enforced both by this application check and by the database's unique `one_active_run` index over requested/running statuses, so a race between two starts is also returned as a conflict. Finished and stopped runs do not block a new request.

For a dispatch, the selected IDs come from the dispatchable queue. For an evaluation, the backend first reads labeled-set originals in oldest-first order, creates copies named `{claim_id}-E{run_id}`, and then associates those copy IDs with the run. The copy preserves the claim data while carrying the evaluation run and source ID, so it cannot enter the live dispatch queue.

```mermaid
sequenceDiagram
    participant Handler as Handler UI
    participant API as API routes
    participant Runs as Run store
    participant Worker as Agent worker
    participant Dispatch as Dispatcher
    participant Agent as Claim agents
    participant Outcome as Summary or scorer

    Handler->>API: POST dispatch or evaluation
    API->>Runs: stop stale runs and check active worker
    Runs-->>API: requested run and ordered claim IDs
    API-->>Handler: 202 run requested
    Worker->>Runs: poll and take oldest requested run
    Runs-->>Worker: running run with route and claims
    Worker->>Dispatch: work_run(run)
    Dispatch->>Agent: fan out up to claim_agents
    Agent-->>Dispatch: report for each claim
    Dispatch->>Outcome: finish run
    Outcome-->>Runs: model-free summary or measures
    Runs-->>Handler: current or completed run data
```

*This sequence shows the request, worker claim, bounded fan-out, and persisted completion path.*

## Worker claiming and heartbeat

The worker polls roughly every 10 seconds. A poll both records the worker's route and heartbeat and atomically changes the oldest `requested` run to `running`; a concurrent taker that loses the update takes nothing. The worker's route is fixed when the worker starts (Gateway or direct), and the run records it when claimed.

While working, the worker starts a heartbeat thread that continues polling at the same interval. Those polls refresh the running run's heartbeat but do not take another run: one worker works only one run at a time. If a heartbeat poll fails, it logs the failure and leaves the main run running. At startup, `serve()` marks all running runs stopped before polling; shutdown and SIGINT/SIGTERM do the same. Saved claim steps can therefore be resumed by a later run, while a dead worker is eventually recoverable through stale-run cleanup.

The run lifecycle is:

```mermaid
stateDiagram-v2
    [*] --> requested: API accepts request
    requested --> running: worker takes oldest run
    running --> finished: every claim branch returns
    running --> stopped: shutdown or worker recovery
    requested --> stopped: stale or explicit stop
    finished --> [*]
    stopped --> [*]
```

*This state diagram shows the persisted run statuses and the terminal paths.*

## Dispatch fan-out and per-claim failure behavior

The dispatcher is a LangGraph graph with `list_claims`, `work_claim`, and `finish_run` nodes. `list_claims` uses the IDs stored on the run; it does not re-query or reorder them. `fan_out` emits one `Send` for each ID, and LangGraph's `max_concurrency` is set to the run's `claim_agents` value. Thus a run can use at most the requested number of claim agents, never more than 25, while claims in the same run can work side by side.

Each claim is handed to the harness with its run ID and an evaluation flag. A normal failure is retried once from the beginning, for two claim attempts total. A second failure is converted into a report and does not stop sibling claims or the run. Rate-limit and timeout errors use the graph retry policy (up to three node attempts, with backoff); the claim continues from its saved step. If transient retries are exhausted, dispatch work is reported as **left for the next dispatch**, while evaluation work is reported as **left in progress**. The run still finishes, allowing the persisted claim state to determine the outcome.

```mermaid
flowchart TD
    Start["list claims in stored order"] --> Fan["fan out one Send per claim"]
    Fan --> Bound["run with max concurrency 1 to 25"]
    Bound --> Work["work one claim"]
    Work --> Retry{"transient error"}
    Retry -->|"retry policy"| Work
    Retry -->|"normal failure"| Again{"first claim failure"}
    Again -->|"yes"| Work
    Again -->|"no"| Left["record left report"]
    Retry -->|"success"| Report["record claim report"]
    Left --> Join["all branches return"]
    Report --> Join
    Join --> Finish["finish run"]
```

*This fan-out diagram shows bounded parallel work, claim-level retries, and the non-blocking join.*

## Completion and model-free outcomes

`finish_run` changes a running run to `finished` and then derives its outcome from the claims as they stand at completion:

- A **dispatch summary** counts approved, declined, and referred decisions once, includes held payouts awaiting sign-off, and lists claims left for a handler or for the next dispatch. It is built by `summarize`, with no model call.
- An **evaluation score** reads each evaluation copy beside the handler's expected decision on its original labeled-set claim. An undecided copy is scored as a referral with zero payout. The score computes decision accuracy, right/wrong accuracy, mistake cost, straight-through rate, model cost per claim, seconds per claim, and total run seconds using deterministic scoring functions; it does not ask a model to grade the result.

The evaluation API consequently presents copies beside handler decisions, while dispatch pages expose the summary and run timing. A failed or stopped run does not receive a normal finished outcome; a later dispatch can pick up a claim whose saved attempt remains unclosed.

## Operational and change points

- Keep the run's claim ordering at request time. The dispatcher intentionally consumes `run["claim_ids"]`; changing selection belongs in run creation and must preserve oldest-first behavior and the dispatchable-place rules.
- Treat `claim_agents` as an API and execution bound. The request models enforce 1–25, and `work_run` passes the chosen value to LangGraph's concurrency configuration.
- Preserve copy isolation when changing evaluation storage or scoring. Copies must retain the original's data and source link while staying out of the live queue.
- If changing liveness thresholds, update both stale-run recovery (60 seconds) and worker-online admission (30 seconds), plus the heartbeat tests. Heartbeats are operational control data, not merely UI status.
- The focused tests in `tests/backend/test_runs.py` cover ordering, dispatchable filtering, copy isolation, one-active-run races, bounds, stale runs, and offline workers. `tests/agent/test_worker.py` covers fan-out, retries, heartbeats, shutdown, resumption, and concurrency. `tests/evals/test_scoring.py` covers payout tolerance and mistake-cost semantics.

For the surrounding agent execution model, see [Agent Runtime](../architecture/agent-runtime.md). For handler-facing run and decision context, see [Claims, Decisions, and Payments](../concepts/claims-decisions-and-payments.md). Recovery behavior is also described in [Failure Recovery](./failure-recovery.md).
