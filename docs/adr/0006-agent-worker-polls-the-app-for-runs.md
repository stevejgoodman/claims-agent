# The agent worker polls the app for runs; the app never calls the agent

A handler starts a dispatch or an evaluation in the app, but the agent runs locally. In undercover, the backend calls an agent service on localhost over HTTP. In Phase 2 the Gateway has to reach the app, so the app may not be on the same machine or network as the agent.

Instead, the app records the run as **requested**. A long-running local **agent worker** polls `POST /agent/runs/next` with the agent key about every 10 s. That call atomically takes the oldest requested run (making it running) and returns its claim ids and claim-agent count, or a 204. The worker only ever makes outbound calls to the app, the Gateway and the model providers.

We rejected:
- **The app calls the agent (undercover).** This only works while the app can reach the agent's machine, so it would tie the dispatch design to where the app is hosted, which hadn't been decided.
- **A message queue (SQS) or the worker reading the database directly.** This adds infrastructure or a second way into the system of record, for one run at a time.

## Consequences

- One at a time is enforced in the app. The start route refuses with a 409 naming the active run, and a partial unique index on requested or running runs catches simultaneous clicks. It is no longer an in-process lock in the agent.
- The poll also serves as the worker's heartbeat, during a run as well as between runs. The app refuses to start a run when the worker hasn't checked in for more than 30 s. When a running run's heartbeat is more than 60 s old, the app marks it stopped at the next start, so a dead worker never blocks the platform.
- A start is asynchronous. The handler sees "requested" until the worker takes the run, up to one poll interval.
- Wherever the app is hosted, it never needs a route back to the agent.

Decided in [How does a dispatch get from a handler's click to the local agent?](https://github.com/stevejgoodman/claims-agent/issues/16).
