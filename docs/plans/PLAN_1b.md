# Plan: Brief 1b, the handler-facing app

Branch: `phase2-1b-handler-facing-app`, from `main` after 1a's merge (`30b37c7`). Tests only. Nothing calls a model, AWS or the network.

## Questions settled before building

Brief 1b, read against the code 1a built, ADR 0008 and briefs 2 and 3, leaves these open or disagrees with them. The user accepted all four recommendations below on 2026-12-10.

1. **`/health` or `/api/health`.** ADR 0008 says nothing guards `/health`. Brief 1b names `/api/health` as one of the three open routes. **Recommendation:** `/api/health`, as the brief says, since it is the more specific of the two and 4b's health check can use it.
2. **What `runs/next` returns.** The brief says it returns "its claim ids in order and its claim-agent count". The worker also needs the run's id, to call `runs/{id}/finish`, and its kind, because brief 2 leaves out `search_memory` in an evaluation. **Recommendation:** return `{run_id, kind, claim_ids, claim_agents}`.
3. **A requested run that no worker takes.** The 60 s stale rule covers only running runs. A run that is requested just before the worker dies stays requested, and with no Stop button it blocks every later start. **Recommendation:** a requested run's `heartbeat_at` is set when it is requested, and the stale rule covers requested runs as well as running ones. A live worker takes a requested run within one 10 s poll, so 60 s with nobody taking it means no worker is there.
4. **The worker's route on the queue page.** Brief 3's queue page shows "whether it works through the Gateway or direct" while the worker is online. **Recommendation:** the one worker row keeps the route of the last poll as well as when it was, and the run-status `worker` field returns both.

## Design

### What changes in 1a's tables

- `handlers.password_hash`: nullable. `seed` leaves it empty.
- `claims.run_id`: nullable, a foreign key to `runs`, set only on evaluation copies. 1a already added `claims.source_claim_id`.
- `attempts.run_id`: 1a made it a nullable string with nothing pointing at it. It becomes a nullable integer foreign key to `runs`.

### New tables

| Table | Key | Holds |
|---|---|---|
| runs | integer | `kind` (dispatch / evaluation), `status` (requested / running / finished / stopped), `started_by` (handler), `claim_agents` (1–25), `route` (gateway / direct, null until taken), `requested_at`, `started_at`, `ended_at`, `heartbeat_at`, `labeled_set` and `tiny` (evaluations only), `summary` (a dispatch's, JSON), `measures` (an evaluation's snapshot, JSON) |
| run_claims | (run, position) | run, claim, position. Unique (run, claim) |
| worker | `id = 1` | `last_seen_at`, `route`. A single row, inserted or updated on each poll |
| sessions | id | `token_hash` (SHA-256 hex, unique), handler, `created_at`, `expires_at` |
| sign_in_failures | surrogate | email (lowercased), `failed_at` |

**One run at a time:** a partial unique index on `runs ((status IN ('requested','running'))) WHERE status IN ('requested','running')`. I checked that SQLite accepts it, and Postgres takes the same form.

### Modules in `src/backend/`

New modules, and 1a modules that change, in dependency order:

| Module | What it's for | Depends on |
|---|---|---|
| `enums.py` | Adds `RunKind`, `RunStatus` and `Route` | — |
| `database.py` | The new tables and columns above, and the one-active-run index | `enums` |
| `environment.py` | `deployed()` (true on Lambda, where `AWS_LAMBDA_FUNCTION_NAME` is set) and `app_origins()` (`APP_ORIGINS`, comma-separated) | — |
| `passwords.py` | Argon2id with `argon2-cffi`'s defaults: `hash_password`, `verify` (which also says whether to rehash), and a dummy hash to check unknown emails against. `PASSWORD_RULE`: at least 12 characters | — |
| `accounts.py` | A handler's account: finding one by email whatever its case, and setting a password. `sign_in`, `seed` and `cli` share it | `database`, `passwords` |
| `sessions.py` | Opening a session (a random 32-byte token, storing its SHA-256, 12 hours, never extended), finding the handler for a token, deleting one. The `session` cookie's settings: HttpOnly, SameSite=Lax, Path=/, and Secure unless the host is `localhost` or `127.0.0.1` | `database` |
| `sign_in.py` | Signing in: lowercases the email, applies the lockout (five failures within 15 minutes lock the email for 15 minutes, and tries while locked aren't counted), verifies against the hash or the dummy, rehashes when the defaults have changed, clears failures on success, and opens the session. Every failure gets "Email or password is wrong." | `database`, `passwords`, `sessions` |
| `handler_guard.py` | The `/api` guard: `signed_in_handler` (a 401 "Please sign in again." for a missing, unknown or expired session), `SignedIn`, the Origin check on POST, PUT, PATCH and DELETE (a 403), and `over_limit_handler(action)` (a 403 naming the action, the limit and the handler) | `database`, `environment`, `errors`, `money`, `sessions`, `settings` |
| `errors.py` | Adds `unauthorized` (401) and `forbidden` (403), each status code written once | — |
| `settings.py` | Adds `change(db, name, value, handler)`, which appends a setting change, and `changes_of(db, name)`, newest first | `database` |
| `settings_page.py` | The settings page: the limit in force and its changes newest first, each with the handler's name | `api_models`, `settings` |
| `worker.py` | `seen(db, route)` updates the single row. `worker_status(db)` returns when it was last seen, its route, and `online` (seen within 30 s) | `database` |
| `runs.py` | A run from start to end. `request_dispatch` and `request_evaluation`: the stale rule first, then the 409 for an active run, then the 409 for an offline worker. A dispatch's claims come from 1a's `queue()` filtered to waiting and in progress. An evaluation's copies are made here. Then `take_next` (a conditional update from requested to running), `heartbeat`, `finish` (which calls `summaries` or `scores`), and `stop_running` | `database`, `enums`, `errors`, `places`, `worker`, `run_reads`, `summaries`, `scores` |
| `run_reads.py` | A run's claims in order, each with its place, Decision, payout, cost and seconds in the run. Also the run's cost and time. Used by the summary, the scores and the pages | `database`, `places` |
| `summaries.py` | A dispatch's summary from its claims as they stand: the approved (held included), declined and referred counts, each Payment waiting for sign-off, each claim left for a handler, and each claim left for the next dispatch | `run_reads` |
| `scores.py` | An evaluation scored against `expected_decisions` with Phase 1's `evals.scoring.is_right` and `mistake_cost`, and the measures | `database`, `run_reads`, `evals.scoring` |
| `attempts.py` | `start` takes the run (see "Starting a claim inside and outside a run") and sets `attempts.run_id` when it opens or resumes an attempt. An unclosed attempt in a run that isn't running is closed to the agent: its decision, payment, model calls, steps and failure get a 409 | as in 1a, plus `runs` tables |
| `decisions.py` | Adds `sign_off(db, claim_id, handler)`: a conditional update from held to paid, recording who signed it off, when, and when it was paid, and returns the Payment. A copy is refused | as in 1a |
| `queue_page.py` | The queue page: `queue()` with each claim's type, amount, Decision and payout | `api_models`, `places` |
| `claim_page.py` | The claim page: the claim, its place, the Decision with its Calculation lines, the Payment, each attempt (how it ended, its cost, its time, its `trace_id`, its steps), and "Context used" (the lookup steps' sources once each, grouped by file). A copy also gives its original and its evaluation | `attempts`, `database`, `reads`, `places` |
| `api_models.py` | The Pydantic models for `/api`, kept apart from `models.py` because those are the agent's | `enums`, `money`, `payout`, `models` |
| `api_routes.py` | Two `APIRouter`s under `/api`. `open_router` has `health`, `sign-in` and `sign-out`, and runs only the Origin check. `router` is guarded by `signed_in_handler` and the Origin check, and holds every other route. Each route is thin | most of the above |
| `agent_routes.py` | Adds `POST /agent/runs/next`, `POST /agent/runs/{run_id}/finish` and `POST /agent/runs/stop`. `start_claim`'s body gains `run_id` | as in 1a, plus `runs`, `worker` |
| `seed.py` | Sets every handler's password from `HANDLER_SEED_PASSWORD` when it is set and the database is SQLite, every time `insureco seed` runs. On Postgres it refuses | as in 1a, plus `passwords` |
| `cli.py` | Adds `insureco set-password HND-xx`. It prompts twice with `getpass` on a terminal, or reads one line from stdin, and refuses a password shorter than the rule | as in 1a, plus `passwords` |
| `main.py` | `make_app()`, which turns `/docs`, `/redoc` and `/openapi.json` off when `deployed()`, and includes the `/agent` router and both `/api` routers. `app = make_app()` | `agent_routes`, `api_routes`, `environment`, `errors` |

Dependencies only point down the table, except that `runs` reaches `summaries` and `scores` through `run_reads`. No backend module imports `agent`. `scores` imports `evals.scoring` only.

### Routes

**`/agent`** (agent key, never in the Gateway's file, since `OPERATIONS` stays the six):

| operationId | Route | Body | Returns |
|---|---|---|---|
| `next_run` | `POST /agent/runs/next` | `{route}` | records the worker as seen and beats every running run's heartbeat. Then it takes the oldest requested run and returns `{run_id, kind, claim_ids, claim_agents}`, or a 204 |
| `finish_run` | `POST /agent/runs/{run_id}/finish` | — | the run, finished, with its summary or measures. A 409 if it isn't running |
| `stop_runs` | `POST /agent/runs/stop` | — | the ids of the runs it stopped |
| `start_claim` | as 1a | `{agent_version, trace_id, run_id}` (`run_id` is required and may be null) | as 1a |

**`/api`** (session, except the first three):

| operationId | Route | What |
|---|---|---|
| `health` | `GET /api/health` | `{ok: true}`, open |
| `sign_in` | `POST /api/sign-in` | `{email, password}`: sets the cookie and returns the handler, open |
| `sign_out` | `POST /api/sign-out` | deletes the session row and clears the cookie, then a 204, open |
| `get_me` | `GET /api/me` | the signed-in handler, with `can_sign_off_over_limit` |
| `get_queue` | `GET /api/queue` | each queue claim with its place, type, amount claimed, and its Decision and payout if it has one |
| `get_run_status` | `GET /api/runs/current` | the latest run (kind, status, route, times, who started it) or null, and `worker` (`last_seen_at`, `route`, `online`) |
| `get_latest_dispatch` | `GET /api/dispatches/latest` | the newest dispatch with its claims (place, Decision, payout, cost, seconds), its cost, its time and its summary, or null |
| `start_dispatch` | `POST /api/dispatches` | `{claim_agents}`: a 202 with the requested run |
| `list_evaluations` | `GET /api/evaluations` | evaluations newest first: set, tiny, route, status, measures |
| `get_evaluation` | `GET /api/evaluations/{run_id}` | its measures, and each copy with its original, the agent's decision and payout beside the handler's, `right`, `mistake_cost`, cost and seconds |
| `start_evaluation` | `POST /api/evaluations` | `{labeled_set, tiny, claim_agents}`: a 202 with the requested run |
| `get_claim_page` | `GET /api/claims/{claim_id}` | as `claim_page.py` |
| `sign_off` | `POST /api/claims/{claim_id}/sign-off` | pays a held Payment and returns it. Needs `over_limit_handler("sign off a held payout")` |
| `get_settings` | `GET /api/settings` | the approval limit, who changed it and when, and its changes, newest first |
| `change_approval_limit` | `PUT /api/settings/approval-limit` | `{approval_limit}` (dollars, above 0): appends a change and returns the settings. Needs `over_limit_handler("change a setting")` |

`get_me` isn't in the brief's list. Brief 3's claim page shows sign-off only to a handler who can sign off over the limit, so the pages need to know who is signed in.

### Choices the brief leaves open

- **Run ids and copy ids.** Runs have integer ids. A copy's id is its original's with the run's: `CLM-1104-E7`, as in Undercover. A copy is a copy of every column of the claims row, with `source_claim_id` and `run_id` set. It isn't added to `labeled_set_claims`, so 1a's `in_queue` already leaves it out.
- **Starting a claim inside and outside a run.** With a `run_id`, the run must be running and the claim must be one of its `run_claims`. Otherwise it gets a 409, so a stopped run can never carry on, and a dispatch can never pick up a copy. Resuming an unclosed attempt moves its `run_id` to the run that resumes it. With `run_id` null (one named claim), the claim gets a 409 if it is a copy, or if it has an unclosed attempt whose run is requested or running ("Claim CLM-1004 is being worked by dispatch 7"). A copy is worked only by its own evaluation, so its measures count only that evaluation's work. The reverse isn't guarded: a run's start resumes any unclosed attempt on one of its claims, including one that a live `insureco work` on that claim opened. The app can't tell a live named worker from a crashed one, so brief 2 has to decide this (for example, the worker refusing to dispatch while `insureco work` runs).
- **Cost and time in a run.** A run's cost is the total cost of the attempts whose `run_id` is that run, so a resumed attempt's cost counts with the run that resumed it. A claim's time in a run is the total time of its attempts in that run, each counted only from the run's start to its end (or to now while it runs). This needs no new column, and the time of a dispatch that resumes a stopped one leaves out the gap between them. An evaluation's copies are never resumed across runs, so its measures aren't affected.
- **What scoring uses from Phase 1.** `is_right` and `mistake_cost` from `src/evals/scoring.py`, called with the copy's answer and the handler's decision as dicts, as Phase 1 did. A copy with no Decision is answered as a referral paying 0, as in Undercover. None of the brief's measures needs `checks.py` or `metrics.py`, and importing them would pull in Phase 1's `agent.memory` (which brief 2 deletes) and DeepEval, so the app doesn't import them. `scoring.py` imports pandas, so `pandas` joins the `server` group.
- **The measures,** stored on the run when an evaluation finishes: `decision_accuracy`, `accuracy` (Phase 1's `right`: the decision matches and the payout is within a dollar), `cost_of_mistakes`, `straight_through` (the share not referred), `model_cost_per_claim`, `seconds_per_claim`, `run_seconds`. A held Payment on a copy is an approval like any other. A stopped evaluation has no measures. Its page still shows each copy beside the handler's decision, computed as it stands.
- **The dispatch summary** is stored on the run when it finishes, so a later sign-off doesn't rewrite it. The page shows each claim's place as it stands now.
- **Starting a run.** The stale rule runs first, then the active-run 409, then "The agent worker isn't running" (also a 409, since it conflicts with where the platform stands). A dispatch with no waiting or in-progress claims gets a 409 ("The queue has no waiting or in-progress claims."), not an empty run. `tiny` with the security set gets a 422. A 409 from the one-active-run index during the insert gets the same message, naming the run that won.
- **Deployed or local.** `deployed()` is `AWS_LAMBDA_FUNCTION_NAME` being set, which Lambda always sets. Deployed means the Origin must be `https://` + `Host`. Locally the Origin must be in `APP_ORIGINS`, and an unset `APP_ORIGINS` allows no Origin, so a missing setting fails closed. The Origin check also covers sign-in and sign-out, which stops a cross-site sign-in.
- **The 403's dollars.** It uses 1a's `dollars()`: "Only a handler who can sign off payouts over $1,000.00 can change a setting. Priya Raman can't." The brief's example shows "$1,000". The held-Payment message already shows cents, and one formatter keeps the two the same.
- **Sign-off refusals.** A copy gets a 409 ("CLM-1104-E7 is an evaluation copy; nobody signs it off."), and so does a Payment that isn't held. The 403 from the guard comes before either.
- **The route walk.** It goes through `make_app().routes` and works out each route's guard from its dependencies, not its path. Each `APIRoute` must have exactly one of `the_agent` and `signed_in_handler`, or be one of the three open routes. FastAPI's own `/docs`, `/redoc` and `/openapi.json` are allowed only when not deployed, and a second test builds the app with `AWS_LAMBDA_FUNCTION_NAME` set and finds them gone.
- **API rules on `/api` too.** Every `/api` route also has an operationId and a one-line description, and `rule_breaks` over the whole schema returns `[]`. Brief 3's typed client can then use the names.
- **Tests' base URL** is `http://localhost`, so the session cookie isn't Secure and the test client sends it back. One test checks that the cookie is Secure on another host.
- **Dependencies.** `argon2-cffi` and `pandas` join the `server` group.

### Against Undercover (`week3day3-end`)

| Choice | Undercover | This plan |
|---|---|---|
| Who creates runs | The agent's service, through `/api/runs/*` with the key. The backend calls the service | A handler requests the run. The worker takes it with `runs/next` (ADR 0006) |
| One at a time | A lock in the agent's service | A 409 and a partial unique index in the app (ADR 0006) |
| Copies | `CLM-1104-E7`, made with the evaluation | The same |
| `finish_run`, `stop_runs`, `summarize` | As here | The same shape, with the summary from derived places |
| Scoring | Computed when it's read, with a judge grade | Phase 1's `is_right` and `mistake_cost`, a snapshot stored at finish, and no judge (brief) |
| Guards | Supabase bearer tokens, and `handler_or_agent` | The app's own sessions. Two guards, never combined (brief) |
| `senior(action)` | The 403 naming the action, the limit and the handler | `over_limit_handler(action)`, the same message |
| Settings | One row with every setting, numbered | 1a's append-only `setting_changes`, by name |

## Phases

The brief's steps are reordered so that sign-in comes first. That way every handler route is guarded and tested through a real session from the start.

### Phase 1: Handler sign-in and the two guards (brief step 3)

`handlers.password_hash`, `sessions`, `sign_in_failures`, `environment.py`, `passwords.py`, `sessions.py`, `sign_in.py`, `handler_guard.py` (without `over_limit_handler`), `errors.py`'s 401 and 403, `api_routes.py` with `health`, `sign-in`, `sign-out` and `me`, `main.py`'s `make_app()`, `set-password`, and `seed`'s `HANDLER_SEED_PASSWORD`. `argon2-cffi` joins `server`.

- [x] Signing in with the right password sets a `session` cookie that is HttpOnly, SameSite=Lax and Path=/, and `GET /api/me` with it returns the handler. Only the token's SHA-256 is stored
- [x] A wrong password and an unknown email each get a 401 "Email or password is wrong." The unknown email is still checked against the dummy hash
- [x] Five failures within 15 minutes lock the email. The right password then gets the same 401, and works again 15 minutes after the fifth failure (time moved in the test)
- [x] A session 12 hours old gets a 401 "Please sign in again.", and so do a missing and an unknown cookie. Using a session doesn't extend it
- [x] Sign-out deletes the row, and the old cookie gets a 401
- [x] A hash made with older Argon2 parameters is rehashed on sign-in
- [x] Origin check: a POST with an allowed Origin goes through, and one with no Origin or a foreign one gets a 403, locally (`APP_ORIGINS`) and deployed (`https://` + `Host`)
- [x] The cookie is Secure on a host that isn't localhost
- [x] `set-password HND-03` from stdin lets Priya sign in. A short password and an unknown handler are refused with a message and a non-zero exit
- [x] `seed` with `HANDLER_SEED_PASSWORD` sets every handler's hash locally, and without it leaves them empty, so nobody can sign in
- [x] The route walk: every route is on exactly one guard or in the open list, and a route with neither fails it. A `/api` route with only `X-API-Key` gets a 401. With `AWS_LAMBDA_FUNCTION_NAME` set, `/docs`, `/redoc` and `/openapi.json` are 404s
- [x] By hand: with `HANDLER_SEED_PASSWORD` set, `insureco seed`, `make dev`, then `curl` sign-in with `Origin` in `APP_ORIGINS` returns 200 and a cookie, and `curl /api/me` with it returns Dana Whitfield
- [x] `make check` is green

### Phase 2: Runs, and starting them (brief steps 1.1–1.3)

`runs`, `run_claims`, `worker`, `claims.run_id`, `attempts.run_id` as a foreign key, the one-active-run index, `worker.py`, `runs.py`'s requests with copies, `start_dispatch` and `start_evaluation`.

- [x] A dispatch's `run_claims` are every waiting and in-progress queue claim, by `submitted_on` then id, and leave out decided, held, left-for-a-handler and copied claims (each set up in the test)
- [x] An evaluation of set A, set B and the security set copies each member in that order. Tiny copies only the tiny members. Each copy is `CLM-xxxx-E<run>`, with its original and run set, isn't in `queue()`, and keeps its original's policy and customer. `tiny` with the security set gets a 422
- [x] A second start while one is requested or running gets a 409 naming it ("A dispatch is running")
- [x] Two runs inserted as requested directly against the table raise an `IntegrityError` on SQLite, and the metadata compiled for Postgres has the index with its `WHERE`
- [x] With the worker last seen 31 s ago, or never, a start gets a 409 "The agent worker isn't running"
- [x] A running run whose heartbeat is 61 s old, and a requested run 61 s old, are marked stopped when a new run starts, and the new one is requested
- [x] A claim-agent count of 0 or 26 gets a 422. An empty queue gets the 409
- [x] `make check` is green

### Phase 3: The worker's routes and starting a claim in a run (brief steps 1.4–1.6)

`next_run`, `finish_run` (for now only marking the run finished), `stop_runs`, and `start_claim`'s `run_id`.

- [x] `runs/next` with no requested run gets a 204 and records the worker as seen with its route
- [x] With a requested run it returns `{run_id, kind, claim_ids, claim_agents}` in `run_claims`' order. The run becomes running with that route, and the next poll gets a 204
- [x] A poll during a run updates its `heartbeat_at`
- [x] `runs/stop` marks every running run stopped and returns their ids. `finish` on a stopped run gets a 409
- [x] `start_claim` with a run opens the attempt with that `run_id`. A claim not in the run, and a run that isn't running, each get a 409. Resuming an unclosed attempt from a stopped dispatch in a new one keeps it the same attempt, with the new `run_id`
- [x] `start_claim` with `run_id` null gets a 409 for a claim with an unclosed attempt in a running run, and for a copy. It works for a claim with no attempt in an active run
- [x] The Gateway's file still has exactly the six operations, and `rule_breaks` over the `/agent` schema returns `[]`
- [x] `make check` is green

### Phase 4: Dispatch summaries and evaluation scores (brief step 2)

`run_reads.py`, `summaries.py`, `scores.py`, and `finish_run` calling them. `pandas` joins `server`.

- [x] A finished dispatch whose claims include an approval paid, an approval held, a decline, a referral, a claim left for a handler, an unclosed one and a waiting one stores a summary of 2 approved, 1 declined and 1 referred, with the held Payment's claim and amount, the claim left for a handler, and the two for the next dispatch
- [x] An evaluation of copies with known Decisions against their handlers' decisions gives each copy the same `right` and `mistake_cost` as Phase 1's functions. That includes a payout 50 cents off (right), $2 off (wrong), a held approval (counted as decided), and a copy with no Decision (a referral)
- [x] The rows of one of Phase 1's set B result CSVs, put through the app's per-claim scoring, give the CSV's `right` and `mistake_cost` on every row
- [x] The stored measures are the expected numbers for that small evaluation, including cost and seconds per claim from attempts timed in the test and the run's seconds
- [x] A claim's time counts only from the run's start to its end, and a resumed attempt's cost counts with the run that resumed it
- [x] `make check` is green

### Phase 5: What handlers do (brief step 4)

`over_limit_handler(action)`, `decisions.sign_off`, `settings.change`, `sign_off` and `change_approval_limit`.

- [x] Signing off a held Payment makes it paid, with `signed_off_by`, `signed_off_at` and `paid_at`. The place becomes decided
- [x] Signing off a Payment that is paid, pending or missing gets a 409 and changes nothing. A second sign-off of the same Payment gets a 409
- [x] Signing off a held Payment on a copy gets a 409 and leaves it held
- [x] Changing the limit appends a change with the handler and time. `approval_limit()` returns the new value, and `calculate_payout`'s `needs_sign_off` follows it. A limit of 0 or less, or one that rounds to $0.00, gets a 422
- [x] A handler added in the test who can't sign off over the limit gets a 403 on both actions, worded exactly "Only a handler who can sign off payouts over $1,000.00 can sign off a held payout. <name> can't." and "… can change a setting. …", and nothing changes
- [x] `make check` is green

### Phase 6: The `/api` router for the pages (brief step 5), then the whole-branch review

`api_models.py`, `claim_page.py`, and the read routes. Then the review of the whole branch against `main`, the fixes it calls for, and the final `make check`.

- [x] `get_queue` returns set A's 50 claims with their places, and no copy
- [x] `get_run_status` returns null and the offline worker before any run. Afterwards it returns the latest run with its route and status, and the worker's `last_seen_at`, route and `online` (true at 29 s, false at 31 s)
- [x] `get_latest_dispatch` returns null before any dispatch. After one it returns its claims in order with each place, cost and seconds, the run's cost and time, and the summary once it is finished
- [x] `list_evaluations` is newest first with measures. `get_evaluation` puts each copy beside its handler's decision with `right` false on the misses. A stopped evaluation has null measures
- [x] `get_claim_page` for an approved claim returns the Decision with its Calculation lines and the Payment. It returns each attempt with its state, error, cost, seconds and `trace_id`, and its steps in order. "Context used" lists each looked-up file once, with its system, owner and review date, even when two lookups found the same file. For a copy it also returns `source_claim_id` and the evaluation's run id
- [x] `get_settings` returns the limit, who changed it and when, and its changes newest first, with the seed's change showing no handler
- [x] Every `/api` route but the three open ones gets a 401 without a session (parametrized over the router's routes). `rule_breaks` over the whole app's schema returns `[]`
- [x] The whole-branch review is done and its findings fixed. `docs/STATUS.md` says what 1b built, and `make check` is green

**Live check:** none. The brief makes this slice tests only.
