# Brief 1b: The handler-facing app

Read first: [the briefs' README](README.md), [brief 1a](1a-agent-facing-app.md) (built), [ADR 0006](../adr/0006-agent-worker-polls-the-app-for-runs.md), [ADR 0007](../adr/0007-steps-a-handler-sees-are-app-records.md).

## Where we're heading

Handlers sign in to the app, start dispatches and evaluations, sign off held Payments and change the approval limit. The agent worker, built in brief 2, takes runs by polling the app; the app never calls the agent. This slice adds runs, sign-in and the `/api` router the handler pages (brief 3) read, on SQLite, with tests only.

## Step 1: Runs

1. **Tables:** `runs` (kind dispatch or evaluation; status requested, running, finished or stopped; who started it; the claim-agent count, 1–25; `route`, gateway or direct; `heartbeat_at`; start and end; for an evaluation, the labeled set, tiny, and a snapshot of its measures), `run_claims` (run, claim, position), and a single row for when the agent worker was last seen. Claims gain `run_id` and the source claim id, for evaluation copies.
2. **Starting a run** is a handler route. Any signed-in handler can start one:
   - A **dispatch** chooses its claims when it's requested: every claim in progress or waiting, ordered by `submitted_on` then claim id, using 1a's derived place, stored in `run_claims` in that order.
   - An **evaluation** names set A, set B or the security set, whether to use only the tiny subset (not for the security set), and the claim-agent count. The app makes an **evaluation copy** of each claim when the run is requested, in `run_claims`' order. A copy has its own id, never shows in the queue, is never picked by a dispatch, and can't be signed off.
3. **One at a time:** while any run is requested or running, starting another gets a 409 naming it ("A dispatch is running"). A partial unique index on runs whose status is requested or running catches two clicks at once, on SQLite and Postgres. Starting a run gets "The agent worker isn't running" when the worker last checked in more than 30 s ago.
4. **The worker's routes**, on the `/agent` router with the agent key, never in the Gateway's file:
   - `POST /agent/runs/next`, with the worker's route (`gateway` or `direct`): records the worker as seen, then atomically takes the oldest requested run, marks it running with that route, and returns its claim ids in order and its claim-agent count, or a 204. It's also the heartbeat during a run, updating `heartbeat_at`.
   - `POST /agent/runs/{id}/finish`: marks the run finished, and builds the dispatch's summary or scores the evaluation.
   - `POST /agent/runs/stop`: marks every running run stopped. The worker calls it when it starts and as it exits.
   - When a run starts, the app first marks stopped any running run whose heartbeat is more than 60 s old.
5. **One named claim** has no run. `start_claim` refuses it while an active run has an unclosed attempt on that claim.
6. A stopped run is never resumed. Its unclosed attempts leave their claims in progress, and the next dispatch carries them on as the same attempts.

Done when: tests cover choosing a dispatch's claims, evaluation copies for each set and for tiny, the 409, the simultaneous-start index, the offline worker, `runs/next` with and without a run, the stale-heartbeat stop, and `start_claim` refusing a named claim inside a run.

## Step 2: Dispatch summaries and evaluation scores

1. When a dispatch finishes, its summary is built from records, with no model: how many claims were approved, declined and referred, each Payment waiting for sign-off, and each claim left for a handler or for the next dispatch.
2. When an evaluation finishes, the app scores it against the expected decisions with Phase 1's `src/evals/scoring.py` (and `checks.py` and `metrics.py` where a measure needs them), computing `right` exactly as Phase 1 did. The measures: how often the decision matches, how often the payout matches too, the cost of the mistakes, the share handled straight through, model cost and time per claim, and the time for the whole run. A held Payment on a copy counts as finished. The snapshot is stored on the run.
3. Phase 1's DeepEval judge metrics that call a model are not run by the app.

Done when: tests score a small evaluation with known answers and get Phase 1's `right`, and check a dispatch summary.

## Step 3: Handler sign-in

1. **Passwords:** Argon2id with `argon2-cffi`'s defaults, rehashed on sign-in when the defaults change. An unknown email is still checked against a dummy hash. `handlers.password_hash` is nullable: `seed` creates handlers who can't sign in, `insureco set-password HND-xx` sets one, and locally `seed` sets every handler's password from `HANDLER_SEED_PASSWORD` when it's set.
2. **Sessions:** a `sessions` table (id, SHA-256 of the token, handler, created at, expires at). The `session` cookie carries a random 32-byte token: HttpOnly, SameSite=Lax, Path=/, and Secure except on localhost. A session lasts 12 hours and isn't extended. Sign-out deletes its row. A missing, unknown or expired session gets a 401 "Please sign in again."
3. **Origin check, in place of CSRF tokens:** a POST, PUT, PATCH or DELETE on a handler route must carry an `Origin` that is in `APP_ORIGINS` locally, or equals `https://` + the request's `Host` when deployed; otherwise a 403.
4. **Lockout:** five failed sign-ins for one email within 15 minutes lock it for 15 minutes, counted in `sign_in_failures`. A locked email gets the same "Email or password is wrong".
5. **Two guards, never both:** the `/agent` router takes only the agent key; the `/api` router takes only a session. The only routes open without either are `/api/health`, `/api/sign-in` and `/api/sign-out`. A test walks `app.routes` and fails if any route sits outside the two routers and that list. A handler route ignores the agent key.

Done when: tests cover sign-in, a wrong password, the lockout, expiry, sign-out, the Origin check both ways, `set-password`, and the route walk.

## Step 4: What handlers do

1. **Signing off** a held Payment pays it at once (held → paid), recording who and when, by conditional update. Copies are refused.
2. **Changing the approval limit** appends a setting change with the handler and the time.
3. Both are guarded by one `over_limit_handler(action)` dependency. Anyone else gets a 403 naming the action, the limit and the handler: "Only a handler who can sign off payouts over $1,000 can change a setting. Priya Raman can't." The seed's three handlers can all sign off over the limit; tests add one who can't.

Done when: tests cover a sign-off, a refused sign-off, a copy refused, a limit change, and a handler who can't.

## Step 5: The `/api` router for the pages

JSON for every page brief 3 builds, with Pydantic models:

- the queue, each claim with its place;
- run status: the current run (requested, running, finished or stopped, with its route) and a `worker` field with when the worker was last seen and whether it's online (seen within 30 s);
- the latest dispatch: its claims and where each stands, cost and time, and summary;
- the scoreboard, newest first, and an evaluation: its measures and its claims beside the handlers' decisions, misses marked;
- a claim: details, the Decision with its Calculation line by line, the Payment, each attempt with how it ended, its cost, time and `trace_id`, its steps, and the lookups grouped by file with each file's source (the "Context used" panel, built from lookup steps). A copy says which claim it copies and which evaluation it belongs to;
- settings: the approval limit with who changed it and when;
- starting a dispatch or an evaluation, signing off, changing the limit.

`/docs`, `/redoc` and the full `/openapi.json` are on locally and off when deployed.

Done when: tests cover each route's shape, and every route on this router needs a session.

## Live check

None. This slice is tests only.

## Not in this slice

The pages themselves (brief 3), the worker (brief 2), a Stop button, rejecting held payouts, agent configuration versions and improvement rounds.

## Undercover reference

At `week3day3-end`: `backend/runs.py` (`create_dispatch`, `create_evaluation`, `finish_run`, `stop_runs`), `backend/dependencies.py` (guards; ours has no combined `handler_or_agent`), `backend/configuration.py` (settings), the scoring in the backend's run finish.

Background: [How does a dispatch get from a handler's click to the local agent?](https://github.com/stevejgoodman/claims-agent/issues/16), [How exactly does handler sign-in work?](https://github.com/stevejgoodman/claims-agent/issues/17), [Which route does each kind of run take, and how is it chosen?](https://github.com/stevejgoodman/claims-agent/issues/28), [In what order does Phase 2 get built and switched on?](https://github.com/stevejgoodman/claims-agent/issues/29).
