# Plan: traces Omni can evaluate

Branch: `phase2-omni-evals`, from `main`. No brief covers this slice. It comes from the first Omni evaluation on 15 Dec 2026. Phases 1 to 4 touch no AWS and spend nothing. Phase 5, the live check, spends a little on models and on AgentCore Evaluations, and I ask before it runs. I also ask before any `git push`.

## Context

Omni's evaluators can't score the claim agent's traces today. Every score on the local traces came back as "Failed to parse agent_response from agent-span". Two causes:

1. **The claim graph never replies.** It ends on a tool call: once `record_decision` sets a Decision, the graph goes to PAY or REMEMBER and then to END, and the model is never called again. ADOT records the last message in the state as the agent's output, and that's the `record_decision` result, a tool message. Evaluators look for the agent's reply and find none.
2. **The worker's LangChain spans are in a format AgentCore Evaluations doesn't read.** ADOT's own LangChain instrumentor (`aws_langchain`) writes them under the scope `amazon.opentelemetry.distro.instrumentation.langchain`. AgentCore Evaluations reads LangGraph spans only from `openinference.instrumentation.langchain` or `opentelemetry.instrumentation.langchain` ([Set up LangGraph telemetry for AgentCore Evaluations](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/supported-frameworks-langgraph.html)). Omni's own instrumentation guide for LangGraph also uses OpenInference.

This slice switches the worker's LangChain tracing to OpenInference and gives the claim graph a final reply. ADOT stays as the tracer provider and exporter, and our own `insureco.*` spans stay as they are.

## Design

| Module | Change |
|---|---|
| `pyproject.toml` | Adds `openinference-instrumentation-langchain` to the project's dependencies, which the worker uses. ADOT's loader finds its entry point at startup, so no code registers it. |
| `Makefile` | The worker's line sets `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain`, so only OpenInference traces LangChain. |
| `src/agent/claim_graph.py` | A new last node, `report`, adds one `AIMessage` to the state: the claim agent's reply. The graph is compiled with the name `claim_agent`. `report()`, the one-line report, moves here from `harness.py` as `report_line()`, and the `report` node builds the reply on it. |
| `src/agent/harness.py` | `settle` keeps building its `Outcome` with `report_line()`, now imported from `claim_graph`. |
| `src/agent/tracing.py` | The module docstring says OpenInference traces LangChain and LangGraph, on ADOT's provider (done in Phase 1). |
| `docs/TECH-STACK.md`, `docs/STATUS.md` | The Traces section and the worker's start command. |

The graph's paths after the change. REPORT runs on every path that ends with a Decision and no error:

- SCREEN → REFER → REPORT → END (a security referral)
- … TOOLS → PAY → REMEMBER → REPORT → END (an approval)
- … TOOLS → REMEMBER → REPORT → END (a decline or referral)
- In an evaluation, REMEMBER is skipped: PAY or TOOLS go straight to REPORT.
- AGENT → END is unchanged. The model stopped without a Decision, its own last message is already text, and `settle` fails the attempt.
- An error after the Decision, such as an app error from the Payment, ends the graph before REPORT. `settle` logs it and the claim keeps its Decision, but that trace has no reply.

`settle`'s pick-up of a Decision recorded just before a stop goes through `after_tools`, so it reaches REPORT too. An unclosed attempt checkpointed by the old graph resumes at its next node and then reaches REPORT.

What the reply says, for example:

```
CLM-1001  approve  $420.00. Policy wording 3; Claims manual 5–6, 9. The carrier confirms a crew-related cancellation …
```

- It is `report_line()`'s line (Decision, payout, and "waiting for sign-off" or "its payment refused by the Gateway"), then the Decision's section and its reason.
- The reply isn't a step (the glossary lists what steps are), so it records no step and makes no app call.

Checked against `docs/CODING-STANDARDS.md`:
- The report line is written once, in `claim_graph`.
- Each module keeps to its job: the graph says how a claim ended, and the harness settles the attempt.
- The framework's own way is used: an entry-point instrumentor, and a graph node and edges.
- Comments describe only what exists.

## Choices this slice makes

1. **The reply is built by code from the Decision, not written by the model.** It costs nothing, can't disagree with the Decision record, and matches INTENT: the claim agent "reports back in a line", and summaries are "built from our records, with no model writing it". The reply extends that line with the section and the reason; the harness's `Outcome.line` stays INTENT's line, and a failed attempt has no reply. The cost: judges then score the Decision and the reason the model wrote in `record_decision`, not a separate summary. That's the thing worth scoring.
2. **ADOT's `aws_langchain` is turned off by name** with `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS`, the way its README documents. ADOT's default "auto" mode also skips it when another LangChain instrumentor is installed, but only a code comment says so. Phase 1 checks that only one of the two runs.
3. **The claim graph is named `claim_agent`.** OpenInference then marks its span as an `AGENT`, not a generic `CHAIN`, and Omni lists it by that name.
4. **Left out of this slice.** Each is a separate change; ask if you want any of them here:
   - In a run, every attempt's spans sit under the dispatcher's span, so a run is one trace, and each attempt's stored `trace_id` is the run's.
   - A session for a whole claim. OpenInference sets `session.id` to the attempt's checkpoint thread, so a session is one attempt, not one claim; session-level evaluators would score attempts.
   - Expected answers (the handlers' decisions) for the judges, so they score whether the Decision is right.

## Phases

### Phase 1: OpenInference traces LangChain

- [x] `openinference-instrumentation-langchain` added with `uv add`; `uv.lock` updated.
- [x] The Makefile's worker line and STATUS's start command set `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=aws_langchain`.
- [x] Under `opentelemetry-instrument`, with that setting and `OTEL_TRACES_EXPORTER=none`, a one-line Python check shows that OpenInference's `LangChainInstrumentor` is instrumented and ADOT's isn't. Result: `openinference: True  aws_langchain: False`. Without the setting, and without `AGENT_OBSERVABILITY_ENABLED`, both are instrumented, so the setting is needed.
- [x] A new test, `tests/agent/test_traces.py`, works a claim with the stub model under OpenInference's instrumentor, on the tests' one `TracerProvider` and its in-memory exporter. OpenTelemetry takes only the first provider set, and our `insureco.*` spans go to it:
  - The claim's spans have the scope `openinference.instrumentation.langchain`.
  - Our `insureco.security_check` and `insureco.claim` spans are in the same trace.
- [x] `make check` passes.

### Phase 2: the claim agent replies

- [x] `report` node in `claim_graph.py`, building the reply on `report_line()`; the one-line report moved there from `harness.py`; the graph compiled with the name `claim_agent`.
- [x] Tests in `tests/agent/test_claim_graph.py`. The last message in the claim's checkpointed state is an `AIMessage` holding the reply, for:
  - an approval paid;
  - an approval held, which says "waiting for sign-off";
  - a decline;
  - a security referral;
  - an evaluation copy;
  - a Decision picked up after a stop (checked in the existing pick-up test: only an approval not yet paid can be picked up, since a decline closes the attempt);
  - and, in `tests/agent/test_gateway_route.py`, a payment the Gateway refused.
- [x] A model that stops without a Decision still fails the attempt, with no reply added.
- [x] The existing step-kind tests pass unchanged: the reply adds no step.
- [x] `make check` passes.

### Phase 3: the reply is the agent span's output

- [x] `tests/agent/test_traces.py` checks the claim agent's span as an evaluator reads it:
  - `openinference.span.kind` is `AGENT`;
  - `input.value` holds "Claim CLM-…";
  - the last message in `output.value` is an AI message holding the reply.
- [x] `make check` passes.

### Phase 4: docs and the branch review

- [x] TECH-STACK's Traces section and STATUS (what's built, the start command) updated.
- [x] A fresh subagent reviews the whole branch against `main`, as PROCESS says; its findings are fixed or answered.
- [x] `make check` passes.

### Phase 5: live check (spends money; I ask first)

Locally, direct route, under Omni with `.env.omni`, `insureco work` for three set A claims: CLM-1001 (an approval), CLM-1012 (a decline) and CLM-1002 (a referral).

- [ ] Each claim is its own trace in `.omni/traces.jsonl`, with no span under the scope `amazon.opentelemetry.distro.instrumentation.langchain`.
- [ ] Omni's evaluators run on the three trace ids, from `.omni/` with the AIOps profile, and return scores, not parse errors:
  - `Builtin.Correctness`
  - `Builtin.Faithfulness`
  - `ThirdParty.DeepEval.TaskCompletion`
- [ ] Each trace in Omni's trace view shows the claim agent's reply as its output.
- [ ] Spend reported:
  - the models, by the OpenRouter key's usage before and after (expected under $0.05, from brief 6's $0.191 for about 120 claims);
  - AgentCore Evaluations' nine calls.

A risk to watch here: the security check's model call runs inside the claim graph, so an evaluator could read its system prompt as the claim agent's. If Instruction-following is wanted later, this check shows whether that happens.

A second risk: OpenInference also marks the graph's `agent` node and its `after_agent` router as `AGENT` spans, because their names hold "agent": three of each for an approval. Their outputs are a tool call and the string `tools`, with no reply. This check shows whether the scores come from the `claim_agent` span. If they don't, a separate change renames the node and the router, for example to `model` and `after_model`.
