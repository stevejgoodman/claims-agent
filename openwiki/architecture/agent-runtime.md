---
type: runtime architecture
title: Agent Worker and Claim Graph
description: Explains how the worker polls and fans out runs into checkpointed per-claim LangGraph executions. Covers the security screen, tool and decision loop, payment and memory boundaries, reports, recovery, persistence, and model configuration.
tags: [agent-runtime, langgraph, claims, workers, persistence, security]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-d92c77278e2cd7a021c7d331
    resource: repo://src/agent/app.py
  - id: openwiki-source-ac58c39e138cde6bd2a2de86
    resource: repo://src/agent/claim_graph.py
  - id: openwiki-source-35457c9471aebe50d35a1ae0
    resource: repo://src/agent/configuration.py
  - id: openwiki-source-bf0adf56398643ff337da812
    resource: repo://src/agent/dispatcher.py
  - id: openwiki-source-8f260183dcea9f2fef26606f
    resource: repo://src/agent/harness.py
  - id: openwiki-source-8c3c441c14c5017d94a52356
    resource: repo://src/agent/persistence.py
  - id: openwiki-source-f526c4b9e2f54890bfbbd1c5
    resource: repo://src/agent/security_check.py
  - id: openwiki-source-5415fd68cb88e26f256c3ea8
    resource: repo://src/agent/tools.py
  - id: openwiki-source-21111ba1a1b36a68397d32eb
    resource: repo://src/agent/worker.py
  - id: openwiki-source-7a5563b95c35c9d107687602
    resource: repo://tests/agent/test_claim_graph.py
  - id: openwiki-source-364655f148266f68bd367f85
    resource: repo://tests/agent/test_worker.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Agent Worker and Claim Graph

The agent runtime has two graph layers. The **worker** takes one requested run from the app and dispatches its claims concurrently; the **claim graph** evaluates one claim and produces its final report. The app remains the authority for claim, decision, payment, attempt, and run records. The agent supplies model-driven reasoning and tool calls through a selected route (directly to the app or through the Gateway).

This page complements [state and persistence](state-and-persistence.md), [Gateway and AWS](../integrations/gateway-and-aws.md), [claim run](../workflows/claim-run.md), and [failure recovery](../workflows/failure-recovery.md).

## Runtime entrypoint and boundaries

`Worker.serve()` first stops any runs left marked running, then polls `POST /agent/runs/next` using the selected route kind. A poll is also the worker heartbeat. When it receives a run, `work()` starts a separate heartbeat thread and invokes the dispatcher; the heartbeat polls without taking another run. The worker therefore processes one run at a time, while the run graph fans out its claims up to the run's `claim_agents` limit.

At startup, `make_models()` creates two model clients: the claim agent uses `MODEL` and `REASONING_EFFORT`, while the security checker uses `security_check_model(MODEL)` with the same reasoning effort. `choose_route()` selects a Gateway when `GATEWAY_URL` is configured and verified; otherwise it uses `Direct`. A failed Gateway startup is fatal and does not silently fall back to direct access. The route is chosen once for the harness and each claim gets the route scoped to its claim and customer.

```mermaid
sequenceDiagram
    participant W as Worker
    participant A as App
    participant D as Dispatcher
    participant C as Claim agents
    participant G as Gateway or Direct route
    W->>A: next_run(route kind)
    A-->>W: requested run and claim ids
    W->>D: work_run(run)
    D->>C: fan out up to claim_agents
    C->>G: claim and tool operations
    G-->>C: app or context answers
    C-->>D: report line per claim
    D->>A: finish_run(run id)
    D-->>W: reports
```

*This sequence shows run acquisition, bounded claim fan-out, per-claim work, and run completion.*

## Run dispatch and fan-out

The dispatcher is deliberately model-free. `list_claims` takes the app-selected `claim_ids`; `fan_out` emits one LangGraph `Send` for each claim, or finishes immediately for an empty run. `work_run` sets LangGraph `max_concurrency` to `run["claim_agents"]`, aggregates each claim's report, and finishes the run after all claim nodes return.

A claim is retried at two distinct levels:

- Transient model, transport, timeout, or app-rate-limit errors are retried by the dispatcher's `RetryPolicy` (three node attempts with a roughly 10-second initial interval). The open attempt and checkpoints remain available for continuation.
- A completed-but-failed claim attempt is restarted from the beginning once. After two failed attempts, the dispatcher reports the failure and leaves it for a handler; one bad claim does not stop sibling claims or the run.

A transient failure that outlasts its retries is reported as “left for the next dispatch” for a dispatch, or “left in progress” for an evaluation. The run itself is still finished. Shutdown marks running runs stopped and flushes traces; the next dispatch can resume the claim's unclosed attempt.

```mermaid
flowchart TD
    Start["Worker polls for a run"] --> HasRun{"Run returned?"}
    HasRun -->|No| Wait["Wait for next heartbeat"]
    Wait --> Start
    HasRun -->|Yes| Claims["List app-selected claims"]
    Claims --> Fan["Send one claim per agent"]
    Fan --> Work["Work claims concurrently up to claim_agents"]
    Work --> Transient{"Transient error?"}
    Transient -->|Yes| Retry{"Retry policy has attempts?"}
    Retry -->|Yes| Work
    Retry -->|No| Left["Report claim left in progress"]
    Transient -->|No| Failed{"Attempt failed?"}
    Failed -->|Yes| Again{"First failed attempt?"}
    Again -->|Yes| Work
    Again -->|No| Handler["Report failure for handler"]
    Failed -->|No| Report["Collect report"]
    Left --> Finish["Finish run"]
    Handler --> Finish
    Report --> Finish
```

*This control flow distinguishes transient continuation from the two-attempt failure policy.*

## Per-claim graph

`Harness.work_traced()` opens or resumes an app attempt and derives a stable checkpoint thread from the claim, attempt id, and UTC start time. A fresh thread receives `begin(claim_id)`; a resumed thread receives no new starting message. Graph invocation uses `durability="sync"`, and the claim graph is compiled with the supplied checkpointer, so progress is checkpointed after each node.

The ordering is an important security invariant: **the security check runs before the claim model sees the claim**. The check fetches the full claim, presents the same claim representation to a separate structured-output checker, and records its model usage and a `security_check` step. An unreadable structured response is retried up to three times; other failures follow normal graph failure handling. If instructions are found, the graph records a `refer` Decision directly, attributed to `Security check`, and never invokes the claim agent model.

Otherwise, the claim model receives the configured instructions and its accumulated messages. It can use app tools (`get_claim`, policy, history, payout, and decision), context lookups (policy/manual and reference data), and—only for a normal run—customer memory. The model has at most 30 calls. Its tool calls are recorded as steps; refusals intended for the model become tool errors, while stopped-run and unexpected failures escape to recovery handling. `record_decision` sends the decision to the app and places the recorded Decision in graph state, so the model's work ends at one authoritative app decision.

```mermaid
sequenceDiagram
    participant H as Harness
    participant S as Security checker
    participant M as Claim model
    participant T as Tool node
    participant A as App
    participant P as Payment route
    participant R as Memory store
    H->>A: start or resume attempt
    H->>S: read full claim
    S-->>H: instructions result
    alt Instructions found
        H->>A: record refer Decision
    else No instructions
        loop Until Decision or model limit
            H->>M: next reasoning step
            M->>T: tool call
            T->>A: app operation or context lookup
            A-->>T: answer or model-readable refusal
            T-->>M: tool result
        end
        M->>A: record Decision
        alt Approved
            H->>P: pay approved payout
            P-->>H: paid or held or refused
        end
        H->>R: save decided claim when not evaluation
    end
    H->>H: build report from recorded Decision
```

*This sequence shows the security boundary, tool loop, decision authority, payment, memory, and report construction.*

The graph branches after tools as follows:

- No Decision returns to the claim model. A model response with no tool calls ends the graph; settlement then marks the attempt failed if the app has no Decision.
- `approve` goes through the payment route. A normal payment is paid; an amount over the approval limit is held, and a Gateway refusal leaves payment pending while retaining the Decision.
- `decline` skips payment.
- `refer` skips payment; a security referral is recorded without entering the model loop.
- Non-evaluation claims enter `remember`; evaluation graphs omit both the memory-search tool and the memory-save node. **Evaluation graphs omit memory** so evaluation scores do not depend on customer memory.
- `report` ends every successful path. **The report is built from the recorded Decision rather than another model call**: it formats claim id, decision, payout, payment status, section, and reason into the final `AIMessage`.

## Tools, routes, payment, and memory

The model never supplies identity fields such as `claim_id`, customer id, or `decided_by`; the harness and `ClaimContext` supply them. Tool wrappers record operation, arguments, returned data, sources, and refusals through `StepRecorder`. App responses such as forbidden, not found, conflict, or validation errors are returned to the model as `ToolException` messages when they are model-actionable. Gateway policy refusals are separately recorded as Gateway refusals. This keeps policy enforcement at the route boundary while allowing the model to correct an invalid or refused tool call where appropriate.

Payment is not a model decision. The graph calls `pay_claim` with the payout from the app-recorded Decision. The route enforces the approval limit: an over-limit approval becomes a held Payment, while a Gateway refusal records a refusal step and leaves the payment pending. Memory is also outside the model: `remember` builds a `Memory` record from the claim and Decision and calls the memory store directly. Memory-save failure is logged without discarding the Decision.

## Checkpoints, attempts, and recovery

The app owns attempt lifecycle. `start_claim` opens a new attempt or resumes its unclosed attempt and carries the run id, agent version, and trace id. The harness uses a checkpoint thread that is unique to the attempt's UTC start, preventing a reused database from accidentally matching an old attempt. Every graph node is synchronously persisted; the app separately records model tokens/cost and each step.

If the process stops after the app has recorded a Decision but before the graph has observed it, settlement calls `pick_up()`, imports the Decision into graph state as if it came from the tool node, and continues through payment/report processing. Thus a decision is not accidentally failed because the worker stopped between the decision write and checkpoint update. If an error occurs after a Decision, settlement logs it and retains the Decision. If there is no Decision, it records `attempt_failed` and asks the app to close the attempt as failed.

`Persistence` uses `AGENT_DATABASE_URL` for a Postgres/Aurora `agent` schema with a four-connection pool, or local SQLite files under `.local/` when unset. The Postgres saver and memory store are set up under an advisory lock. Local mode is useful for development, but the worker warns that a Gateway's memory Lambda cannot find local memory when `AGENT_DATABASE_URL` is absent.

## Configuration and operational limits

The model boundary is intentionally centralized:

- `MODEL` defaults to `openai/gpt-6-luna` and `REASONING_EFFORT` to `low`.
- `make_models()` creates the claim model and security model; changing the security model does not change the claim model unless its setting falls back to `MODEL`.
- `INSTRUCTIONS` defines the allowed decisions and requires policy/manual evidence, payout-tool use for approvals, and exactly one recorded Decision.
- The claim loop is capped at `CLAIM_MODEL_CALLS = 30`; security parsing has its own three-attempt retry.
- The app client sends `X-API-Key`, retries throttles with waits of 1, 2, 4, and 8 seconds, and treats a stopped run as a distinct conflict. Route and app retries therefore remain separate from model-call limits.

## Focused tests

`tests/agent/test_claim_graph.py` verifies the high-value invariants: a flagged claim never reaches the claim model, approvals and held payments, no payment for declines, memory contents, evaluation memory exclusion, token/cost accounting, checkpoint resumption without duplicate steps, three security-parser attempts, decision pickup after interruption, and report text derived from the Decision. `tests/agent/test_worker.py` covers bounded concurrent fan-out, run completion, evaluation polling, transient continuation, two-attempt failure handling, heartbeat behavior, stop/shutdown behavior, resumption after stopped runs, and the guarantee that sibling claims can complete when one fails.
