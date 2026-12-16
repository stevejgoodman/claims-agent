---
type: architecture concept
title: State, Checkpoints, and Persistence
description: Where InsureCo stores application records, agent checkpoints, customer memory, traces, and model usage across local SQLite and deployed Aurora. Explains isolated setup, reset boundaries, customer namespaces, and evaluation behavior.
tags: [state, persistence, sqlite, aurora, checkpoints, memory, observability]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-ac58c39e138cde6bd2a2de86
    resource: repo://src/agent/claim_graph.py
  - id: openwiki-source-8f260183dcea9f2fef26606f
    resource: repo://src/agent/harness.py
  - id: openwiki-source-8c3c441c14c5017d94a52356
    resource: repo://src/agent/persistence.py
  - id: openwiki-source-5415fd68cb88e26f256c3ea8
    resource: repo://src/agent/tools.py
  - id: openwiki-source-c6ee20e4051d0e7fd88a7eef
    resource: repo://src/agent/tracing.py
  - id: openwiki-source-cba3bffb6e2ef1d0916c05b9
    resource: repo://src/backend/database.py
  - id: openwiki-source-f1527e6e8c302c234151684b
    resource: repo://src/insureco/cli.py
  - id: openwiki-source-696804d76a4b27012f6d5629
    resource: repo://src/insureco/db_init.py
  - id: openwiki-source-8822b4ea2631de31c9f9b961
    resource: repo://src/memory_store/settings.py
  - id: openwiki-source-cb5b6b39812898c7e0ec166f
    resource: repo://src/memory_store/store.py
  - id: openwiki-source-8e15b0a1ca8c94ad39466bfe
    resource: repo://tests/agent/test_persistence_postgres.py
  - id: openwiki-source-592e791cefdba7fe8a208290
    resource: repo://tests/backend/test_database.py
  - id: openwiki-source-6d563e84f6aed1e05e952ae8
    resource: repo://tests/insureco/test_db_init.py
  - id: openwiki-source-c9bc2e74bf5ee7bb0064ca77
    resource: repo://tests/memory_store/test_store.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# State, Checkpoints, and Persistence

InsureCo has three deliberately separate state planes. The **app database** is the system of record for customers, policies, claims, attempts, steps, decisions, payments, runs, and settings. The **agent persistence** holds LangGraph checkpoints and semantic customer memory. **Observability** receives traces, while model token usage and cost are also recorded on the app attempt. This separation lets an agent resume work without making its working state part of the claims schema—and lets an agent reset avoid deleting claims or payments.

```mermaid
flowchart TD
    Work["Agent worker"] --> App["App database"]
    Work --> Graph["LangGraph checkpoint saver"]
    Work --> Memory["Customer memory store"]
    Work --> Trace["OpenTelemetry traces"]
    Model["Model calls"] --> Work
    Model --> Usage["Attempt token and cost totals"]
    Usage --> App
    App --> Record["Claims, attempts, steps, decisions, payments"]
    Graph --> Resume["Resume by attempt thread"]
    Memory --> Search["Read earlier claims in customer namespace"]
    Setup["db-init and first worker setup"] --> App
    Setup --> Graph
    Setup --> Memory
```

*The flow shows the independent owners of business records, resumable graph state, customer memory, and telemetry.*

## The app database is authoritative

`backend.database` defines the application metadata. With no `DATABASE_URL`, `engine_for()` creates `.local/app.db`; with PostgreSQL it translates the same tables into the `app` schema. Local SQLite enables foreign keys and WAL, and serializes request transactions with a 60-second lock because SQLite permits only one writer. A normal Postgres process uses a four-connection pool; deployed Lambda uses `NullPool`, so a Lambda invocation keeps no connections between requests.

The schema models the lifecycle rather than merely storing final outcomes:

- `customers`, `policies`, `claims`, and `earlier_claims` contain the claim context and customer history.
- `runs` and `run_claims` coordinate dispatches and evaluations; a partial unique index permits only one requested or running run.
- `attempts` own agent version, trace ID, timestamps, security result, input/output tokens, and cost. A partial unique index permits only one unclosed attempt per claim.
- `steps`, `calculations`, `decisions`, and `payments` preserve the work visible to handlers and the payment lifecycle. `sessions`, `handlers`, `setting_changes`, and `worker` support the application boundary.

The database enforces foreign keys, enum values, uniqueness, and the one-unclosed-attempt invariant. The focused database tests verify that the SQLite and Postgres metadata agree, that tables translate to `app`, that invalid states are rejected, and that concurrent duplicate unclosed attempts fail rather than silently creating two resumptions ([database tests](../../../tests/backend/test_database.py)).

## Checkpoints and resumable attempts

`agent.persistence.persistence()` opens both the checkpoint saver and memory store for the worker lifetime. Locally, LangGraph uses `SqliteSaver` at `.local/checkpoints.db`; when `AGENT_DATABASE_URL` is set, it uses `PostgresSaver` through a pool of up to four connections in the `agent` schema. The checkpoint store is therefore separate from the app's `.local/app.db` and Postgres `app` schema.

The harness derives a stable thread ID from `claim_id`, the attempt ID, and its UTC start time. It passes that ID to LangGraph and invokes with `durability="sync"`, so each graph step is checkpointed. A transient provider or transport failure is re-raised with the progress left in place; the next worker invocation finds the existing graph state and continues it. If the worker stopped after the app recorded a decision but before the graph checkpoint saw it, `Harness.settle()` picks the decision up and resumes the graph toward payment/reporting. A non-transient run failure without a decision records `attempt_failed` and fails the claim instead of leaving an ambiguous completed attempt ([harness](../../../src/agent/harness.py), [persistence](../../../src/agent/persistence.py)).

Aurora setup is intentionally serialized. The persistence code takes PostgreSQL advisory lock `4_756_801` on a separate connection, polling with `pg_try_advisory_lock` rather than holding a blocked statement, then runs `PostgresSaver.setup()` and `PostgresStore.setup()` under that lock. This matters when a worker and `insureco work` start simultaneously against an empty schema; the Postgres integration test opens both persistences concurrently and requires that setup completes without deadlock ([Postgres persistence test](../../../tests/agent/test_persistence_postgres.py)).

## Customer memory and namespace isolation

Memory is a separate LangGraph store, indexed over the `text` field with `text-embedding-3-small`, 1,536 dimensions, and cosine distance. Local runs use `.local/memory.db` and `SqliteStore`; Aurora runs use `PostgresStore` on the agent pool. A saved note contains a decided claim summary and outcome—claim ID, decision, payout, policy section, reason, incident details, and items—but deliberately excludes the story and documents.

Every operation uses the namespace `("customers", customer_id)`. Searches therefore cannot cross customer boundaries, return at most three results, and exclude the claim currently being worked. Saving the same claim key replaces its note rather than creating duplicates. These are customer-data isolation rules, not just an indexing convention; the memory tests cover same-customer recall, cross-customer emptiness, self-exclusion, replacement, and the restricted note shape ([memory store](../../../src/memory_store/store.py), [memory settings](../../../src/memory_store/settings.py), [memory tests](../../../tests/memory_store/test_store.py)).

The memory role is intentionally **read-only**. `insureco db-init` grants `insureco_memory` `USAGE` on the relevant schemas and `SELECT` only on `agent.store` and `agent.store_vectors` when those tables exist. It does not grant access to checkpoint tables, which may contain claim text. The memory Lambda searches with `refresh_ttl=False`: a normal LangGraph search can refresh a TTL with an `UPDATE`, but this read-only role must not write. The setup tests verify both the narrow grants and the no-update search behavior ([database initialization](../../../src/insureco/db_init.py), [memory tests](../../../tests/memory_store/test_store.py)).

### Evaluations are memory-free

An evaluation uses copied claims and builds the graph with `evaluation=True`. Its tool set omits memory search, and its graph routes directly from payment/tool completion to report rather than the memory-save node. Consequently, evaluation results cannot read or write customer memory and do not contaminate future production decisions. The regular dispatch path saves a decided claim after payment handling; a memory failure is logged without removing the app Decision ([claim graph](../../../src/agent/claim_graph.py), [harness](../../../src/agent/harness.py)).

## Traces and model usage

Each claim attempt starts an `insureco.claim` OpenTelemetry span and stores its trace ID on the app `attempts` row. Model calls create child spans with input tokens, output tokens, and cost attributes; the same usage is accumulated on the attempt through `record_model_call`. Step spans cover security checks, payments, and memory saves. A configured OpenTelemetry provider exports the spans; without one, the instrumentation is inert apart from the generated trace ID. The worker flushes pending spans when it exits. Thus traces answer operational “what happened?” questions, while the app attempt remains the durable accounting source for token totals and model cost ([tracing](../../../src/agent/tracing.py), [claim graph](../../../src/agent/claim_graph.py), [database](../../../src/backend/database.py)).

## Setup, environments, and reset boundaries

`insureco db-init` runs as the master user and idempotently creates the `vector` extension, `app` and `agent` schemas, the three roles, role search paths, and role secrets. The app role owns `app`; the agent role owns `agent`; the memory role receives only the store-table reads described above. Passwords are reused from existing secrets unless `--rotate` is requested, and secrets are written only after the SQL transaction commits. If a new secret write fails, the command says to run `db-init --rotate` again. Run `db-init` again after the worker first creates the store tables so the deferred memory grants can be applied ([db-init](../../../src/insureco/db_init.py), [db-init tests](../../../tests/insureco/test_db_init.py)).

`insureco env pull --env <env>` writes deployed role settings into `.env`, causing the worker to use Aurora; `insureco env clear` removes those values and restores the local key. Keep the app and agent URLs distinct: `DATABASE_URL` selects app persistence, while `AGENT_DATABASE_URL` selects checkpoints and memory.

Reset is an explicit safety boundary:

- `insureco reset --confirm <env>` is the app reset and drops the app database tables through the app reset path.
- `insureco reset --agent` calls `agent.persistence.clear()`. Locally it removes only `.local/checkpoints.db` and `.local/memory.db`; on Aurora it truncates only tables in the `agent` schema whose names begin with `checkpoint` or `store`.

The agent reset never drops or truncates app tables, so claims, attempts, decisions, payments, and usage remain intact. The CLI rejects ambiguous reset arguments and does not allow `--env` with `--agent`; to clear deployed agent state, pull the environment first and then reset the local agent target. This isolation is covered by the reset dispatch and persistence implementation ([CLI](../../../src/insureco/cli.py), [agent persistence](../../../src/agent/persistence.py)).

## Safe extension checklist

When adding persisted state, first decide which plane owns it: business truth belongs in `backend.database`; resumable graph state belongs in the checkpoint saver; reusable, customer-scoped decided-claim context belongs in memory; diagnostic timing belongs in tracing. Preserve the customer namespace and evaluation exclusion. For Aurora additions, extend `db-init` grants deliberately—especially never broaden the read-only memory role to checkpoints—and put setup under the existing advisory-lock path. Finally, update both local and Postgres-focused tests and verify that agent reset still leaves app tables untouched.
