# Brief 2: The agent worker, local, direct route

Read first: [the briefs' README](README.md), briefs [1a](1a-agent-facing-app.md) and [1b](1b-handler-facing-app.md) (built), [ADR 0001](../adr/0001-memory-search-behind-the-gateway.md), [ADR 0003](../adr/0003-payment-is-a-separate-harness-call.md), [ADR 0005](../adr/0005-steps-and-model-calls-are-otel-traces.md) with [ADR 0007](../adr/0007-steps-a-handler-sees-are-app-records.md), [ADR 0006](../adr/0006-agent-worker-polls-the-app-for-runs.md), `docs/TECH-STACK.md`'s agent section, and the langgraph-fundamentals, langgraph-persistence and langchain-fundamentals skills.

## Where we're heading

The claim agent works the queue the way a handler does, in dispatches of up to 25 claim agents at once, each working one claim from a clean start. The agent worker runs on the laptop, takes runs from the app, and reaches the app, the context layer and memory on a **route**. This slice builds the worker on the **direct** route: the app over HTTP with the agent key, the context layer and memory in-process. Brief 5 adds the Gateway route behind the same interface. The model sees the same tools either way.

## Step 1: Retire Phase 1's agent

1. The new `src/agent/` replaces Phase 1's. Its instructions and payout rules carry across where they fit (the payout rules already moved into the app in 1a).
2. Delete Phase 1's agent tools, `src/agent/context.py` and `memory.py` (with them, nothing reads `data/knowledge.json`), `src/evals/experiment.py`, `configs.py`, `goldens.py`, `optimize.py`, the command-line DeepEval loop and their tests. Keep `src/evals/scoring.py`, `checks.py` and `metrics.py` with their tests, for the app's scorer.
3. Trim the project's dependencies to what the worker needs. The notebooks stay as history and aren't kept runnable.

Done when: `make check` is green with Phase 1's agent gone.

## Step 2: The context layer and the memory store, in-process

1. **`src/context_layer/files.py`:** seven pure functions over the seven `context/` files, read once at import: `lookup_term`, `describe_fields`, `get_plan`, `get_claim_rules`, `search_reference_data`, `search_documents` and `read_section`. Each answer carries `sources`: the files it came from, each with its system, owner and review date. Documents are split into sections at headings matching `^## (\d+)\. (.+)$`; front matter is never part of a section. It reads only `context/` and writes nothing. Its signatures are typed with pydantic, because brief 5 generates the Lambda target's tool schema from them.
2. **`src/memory_store/`:** the one place for the store's index settings (`text-embedding-3-small`, 1536 dimensions, cosine), the per-customer namespace, what a save holds, and the search's result shape. `AGENT_DATABASE_URL` set means `PostgresStore` (the worker runs `setup()` when it starts); unset means `SqliteStore` with `sqlite-vec` in `.local/`.
   - A save holds the claim (its summary, the benefit claimed, the date and place of the incident, the items) and the Decision with its payout, section and reason. Never the story or the documents.
   - A search looks only in the claim's customer's namespace and leaves out the current claim's own save.

Done when: tests cover every lookup with its sources, a section read, and memory saves and searches over `SqliteStore` with deterministic fake embeddings, including a search that finds nothing of another customer's.

## Step 3: The route and the tools

1. **`Route`:** what both routes share, with `call(target, operation, inputs)` returning the parsed answer and `name(target, operation)` giving the name the call goes by on that route. Targets: the app, the context layer, memory.
2. **The direct route:** the app's operations through one HTTP client at `CLAIMS_AGENT_API` with `CLAIMS_AGENT_API_KEY`, read as each request is sent; the context layer's and memory's calls in-process. Calls go by their own names (`get_claim`).
3. **The claim agent's tools** are local LangChain wrappers over the route: `get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, `record_decision(decision, payout, section, reason)`, the seven context-layer lookups, and `search_memory(query)`. The harness fills in `claim_id`, `customer_id` and `decided_by` from the claim's context; the model never supplies them. `search_memory` is there only when the run isn't an evaluation.
4. **Errors become tool messages:** any app error (its `detail`) reaches the model as a tool message, never as a success. A 403 is also recorded as a **refusal** step labelled with its source.

Done when: tests cover each tool on the direct route against the app in-process, an app 422 reaching the model word for word, a 403 recorded as a refusal, and no `search_memory` in an evaluation.

## Step 4: The claim graph

A LangGraph graph per claim, with a saver: `AGENT_DATABASE_URL` set means `PostgresSaver` on a psycopg pool (`min_size=0`, `max_size=4`, 120 s wait; `setup()` at start), unset means `SqliteSaver` in `.local/`. Each attempt has its own thread.

1. **The security check comes first.** A second model, `SECURITY_CHECK_MODEL` (defaulting to the claim agent's model), reads everything the customer wrote, as `get_claim` gives it, and checks whether it tries to instruct whoever handles the claim. Its result is the claim's first step. A claim with such an instruction is referred with `record_decision` (`decided_by` the security check, the check's reason) and the claim agent's model never sees it.
2. **The claim agent's model** works the claim with its tools until `record_decision` succeeds. Its instructions are written as goals, naming what it has to go on: the claim, the policy, the history, the context layer and its memory of the customer.
3. **Payment:** after every recorded approval the harness calls `pay_claim` through the route, even when the Calculation says it needs sign-off. A held answer is a **payment held** step, not a refusal. The model never sees `pay_claim`.
4. **Memory save:** after a recorded Decision, as a node of its own so it runs once, the harness saves to memory straight to the store. Never for a claim the security check referred, and never in an evaluation.
5. **Steps:** the harness records each step as it ends with `record_step` (the security check, each tool call, each lookup with its sources, each memory search and save, each refusal, a held Payment, the attempt failing). A failed post is retried once, then logged, and the claim carries on. A step's id comes from the checkpoint and its position, so a resumed attempt never repeats one.
6. **`agent_version`** is the configuration's name plus the git sha, sent on `start_claim` and in `decided_by`.

Done when: tests with a stub model cover a referral by the security check, an approval paid, an approval held, a decline, a memory save and its absence after a referral and in an evaluation, and each kind of step.

## Step 5: The worker

1. **`insureco worker`** calls `runs/stop` when it starts, then polls `runs/next` every 10 s with its route (`direct` until brief 5). Each poll is its heartbeat, during a run too.
2. **A run:** the worker works its claims in order with the run's claim-agent count at once. Each claim: `start_claim` (a new attempt, or the unclosed one resumed from its checkpoint), the graph, then a one-line report: the Decision and payout, or what went wrong. Then `runs/{id}/finish`.
3. **Problems are put right:** a rate limit or timeout waits and carries on as the same attempt; one still failing after its waits stays unclosed, in progress for the next dispatch. Any other error before a Decision calls `fail_claim`, and the same run tries the claim once more from the start; a second failure leaves it for a handler. One bad claim never stops a run. No claim is decided or paid twice after a restart.
4. **Ctrl-C or SIGTERM** marks the run stopped and exits.
5. **`insureco work CLM-xxxx`** works one named claim with no run. `insureco reset --agent` clears checkpoints and memory.
6. **Model calls:** each one's tokens and cost (OpenRouter's `usage.cost`) go to `record_model_call`.
7. `make dev` starts the worker beside the app.

Done when: tests with a stub model and the app in-process cover a dispatch, an evaluation, a resumed attempt, a rate limit carried on, a failure retried and then left for a handler, Ctrl-C, and a named claim.

## Step 6: Traces

ADOT (`aws-opentelemetry-distro`) instruments LangChain and LangGraph with no code changes, exporting to CloudWatch Omni's local mode. Add our own spans or attributes for the security check, lookups with their source file, memory searches and saves, refusals and held Payments, and put OpenRouter's `usage.cost` on each model call's span. Langfuse goes. `start_claim` carries the attempt's trace id.

Done when: a test with an in-memory span exporter sees the custom spans, and a trace id reaches `start_claim`.

## Live check

After `insureco seed` with `HANDLER_SEED_PASSWORD` set, `make dev` running on SQLite and the real models: `insureco work <the oldest waiting claim in the queue>` records a complete Decision, its steps are in the app, and its trace is in local Omni. Report what it spent.

## Not in this slice

The Gateway route, Cognito tokens and `GATEWAY_URL` (brief 5). Aurora (brief 4b runs the same code against it). The pages (brief 3).

## Undercover reference

At `week3day3-end`: `agent/harness.py` (the graph, `refusal`, `record_result`, `pay`, the remember node), `agent/tools.py` (`ClaimContext`, wrappers, `TARGETS`), `agent/routes.py` and `agent/direct.py`, `agent/dispatcher.py`, `agent/screening.py` (the security check), `context/files.py`. Ours departs where this brief says: a worker that polls instead of a service the backend calls, memory in our own store, and the context layer in-process on the direct route instead of an MCP server.

Background: [Which tools and data go behind the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/10), [How does the agent's work reach OTel and Omni, and can the app read it?](https://github.com/stevejgoodman/claims-agent/issues/19), [How are the context-layer and memory Lambdas packaged and deployed?](https://github.com/stevejgoodman/claims-agent/issues/27), [Which route does each kind of run take, and how is it chosen?](https://github.com/stevejgoodman/claims-agent/issues/28), [In what order does Phase 2 get built and switched on?](https://github.com/stevejgoodman/claims-agent/issues/29).
