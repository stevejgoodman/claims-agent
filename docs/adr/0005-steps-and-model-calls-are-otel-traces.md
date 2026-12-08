# A claim's steps and model calls are OpenTelemetry traces, not database rows

INTENT has every step on a claim, and the tokens and cost of every model call, "recorded". In Phase 2 these are logging records. The local agent exports them as OpenTelemetry spans through ADOT to CloudWatch Omni, running locally in Phase 2 and remote in Phase 3. DeepEval's tracing is used for evaluations. The app's database keeps only what a measure or decision depends on:
- on each attempt: its `trace_id`, start and end, and rolled-up tokens and cost;
- the security check's result, which a security referral's Decision needs.

We rejected two alternatives:
- A `steps` table and a `model_calls` table in the app. That puts a high-volume log in the system of record and duplicates what the tracing stack already does.
- Keeping both. That's two sources for the same facts.

## Consequences

- Dispatch and evaluation cost and time, and the scoreboard's measures, come from the attempt roll-ups, never from the traces.
- The handler pages' live step view and lookups panel have to get the spans from the tracing side, or link to them. That is not settled here.
- Code-driven "step and cost logging" calls to the app no longer exist. The harness writes the roll-ups when it closes an attempt.

Decided in [What does the backend's data model hold?](https://github.com/stevejgoodman/claims-agent/issues/14).
