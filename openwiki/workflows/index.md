# Files

- [Dispatch, Evaluation, and Claim Run Workflow](claim-run.md) - How handler requests become a single claimed run, how the worker fans it out to bounded claim agents, and how dispatches or evaluations finish. Covers ordering, evaluation isolation, heartbeats, retries, and model-free outcomes.
- [Retries, Restarts, Stops, and Failure Handling](failure-recovery.md) - Explains how claim work distinguishes transient, retryable, stopped, and terminal failures, including checkpoint resume, attempt handoff, run isolation, Gateway translation, and rate-limit backoff.
- [Handler Authentication, Authorization, and Sign-off](handler-sign-in-and-sign-off.md) - How handlers sign in, receive and lose sessions, and pass same-origin and role checks before protected API actions. Explains why agent API keys are separate from handler sessions and how authorized handlers sign off over-limit payments or change settings.
