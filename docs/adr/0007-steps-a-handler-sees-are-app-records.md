# The steps a handler sees are app records; model calls stay in traces

This revises [ADR 0005](0005-steps-and-model-calls-are-otel-traces.md), which rejected a `steps` table and kept every step only in OpenTelemetry traces.

INTENT requires the handler pages to show what the agent is doing on a claim, step by step, behind the app's own sign-in, in Phase 2 and Phase 3 alike. The traces can't provide that:
- In Phase 2, Omni runs locally, so its traces exist only in the developer's IDE and the app can't read them.
- In Phase 3, a trace takes about 5 minutes to appear in CloudWatch, and handlers would need Omni access.

So the app records each **step**: the security check, a tool call, a lookup in the context layer, a search of or save to the memory, a refusal, a Payment held, or the attempt failing.

- **What a step holds:**
  - the attempt it belongs to;
  - its number within the attempt;
  - its time and kind;
  - one line of what happened;
  - for a lookup, the files it found, each with that file's source;
  - for a tool call, the result or the error.
- **How it is sent:** the claim agent's code (the harness) sends each step as it ends, with a harness-only `record_step` call.
  - The call goes straight to the app's `/agent` router with the agent key, never through the Gateway, so the model never sees it.
  - It is keyed by claim, like the other agent calls, and the app accepts it only while that claim has an open attempt.
- **Where traces still rule:** model calls, their tokens, and the full spans stay only in OTel and Omni. Attempt roll-ups still come from the harness, as ADR 0005 says.

We rejected:
- **A span store we run, read by `trace_id`** (a second span exporter, our own Collector, or Jaeger). It adds a service to run in Phase 2, has to be replaced or kept alongside in Phase 3, and shows a second copy of each trace that differs from Omni's.
- **A link out to Omni.** It is impossible in Phase 2 local mode, not live in Phase 3, and we haven't verified that Omni can group lookups by file or make refusals stand out.

## Consequences

- Steps overlap with the spans: two records of some of the same facts. That's accepted because steps are a view for handlers, and no measure or decision reads them.
- Losing a step doesn't stop a claim. The harness retries a failed `record_step` once, then logs the failure and carries on.
- Each step has an id of its own, made from the LangGraph checkpoint and the step's position. The app ignores an id it already has, so an unclosed attempt that is resumed after a restart never repeats a step.
- The "Context used" panel is built from the lookup steps, with no table of its own.
- Each attempt shows its `trace_id`, so a developer can go from a claim page to the full trace in Omni.

Decided in [How are the handler pages built, and how do they show a claim's work live?](https://github.com/stevejgoodman/claims-agent/issues/18).
