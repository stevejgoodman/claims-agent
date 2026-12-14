# Plan: Brief 6, the finish line

Branch: `phase2-6-finish-line`, from `status-brief5-merged` (`main` at `a7abbf6` plus the commit marking brief 5 merged in `docs/STATUS.md`, which isn't on `main` yet). Phases 1 and 2 touch no AWS and spend nothing. From phase 3 on, I ask before each step that changes AWS (a deploy, a quota request, a reset of the deployed database) and before each check that spends money. I also ask before any `git push`. Every AWS command uses `--profile AIOps` in us-east-1, through the AWS CLI and `cdk`, because the AWS MCP server is signed in to another account.

## Context

Phase 2 is switched over when the deployed `dev` stack passes brief 6's six checks. This slice builds nothing new. It runs the checks, fixes what they find (each fix with its tests and review), and brings `docs/STATUS.md`, `docs/TECH-STACK.md`, `data/README.md` and `CLAUDE.md` up to date.

## Questions for you before I build (answered)

1. **Lambda concurrency at N=25.** The account allows 10 concurrent Lambda executions in all (`ConcurrentExecutions: 10`, checked today). The app, the context and memory Lambdas and Cognito's trigger share those 10. Check 2 runs 25 claim agents, and each one calls the app directly (steps, model calls) and through the Gateway, so throttling (a 429) is likely. My plan does two things:
   - **Fix the worker (phase 1)**, so a throttle waits and carries on instead of failing. INTENT asks for this ("a claim that hits a rate limit … waits and carries on").
   - ~~Ask AWS to raise the limit to 1,000~~ (declined), the usual default, through Service Quotas. It's free, but it changes the account and AWS can take hours or days to answer. If it's raised, check 2 shows the agent at its real N. If it isn't, check 2 runs on the fix alone.

   **Answered: no quota request.** Check 2 runs on the account's 10, with the fix.
2. **The pages, without Playwright.** Check 2 starts the dispatch from the queue page, and check 5 signs off from the claim page. The Playwright MCP server isn't connected in this session, and the handler's password should never pass through me. My plan: you set the password with `insureco set-password HND-01 --env dev`, and you make those two clicks on the Function URL while I watch the run through `/api`. Or connect Playwright and give me a session another way.
   **Answered by going ahead:** you set the password and make the two clicks.
3. **The reset command.** The brief says `insureco reset --confirm dev`, but `--confirm` takes the database's name, so the command is `insureco reset --confirm insureco --env dev`. I'll use the real command and leave it as it is. Tell me if you want `--confirm` to take the environment's name instead. **Kept as it is.**

## What reading the code found before any check

1. **A reseeded claim resumes an old checkpoint.** A claim's thread is `CLM-xxxx/attempt-<attempt id>` (`agent/harness.py:48`). `reset --confirm` drops the app's tables, so attempt ids start at 1 again. Checkpoints live in schema `agent`, and an app reset leaves them alone, so after the reset the oldest claim's first attempt lands on the brief 5 live check's finished thread for CLM-1008. The harness then sees a non-fresh thread and resumes a graph that has already ended. Before the checks run, `insureco reset --agent` (after `env pull`) clears checkpoints and memory. Phase 1 also fixes this in the code: see "Choices", point 1.
2. **A throttled app call isn't treated as transient.** The Function URL answers a Lambda throttle with a 429. Here is what happens to it on each route:
   - On the direct route it's an `AppError(429)`. `start_claim` reports the claim "not worked", `record_step` retries once and then drops the step, and a model tool hands the model the error text.
   - On the Gateway route the 429 comes back as "Client error: … status: 429", which becomes the same `AppError`.
   - A throttled context or memory Lambda reaches the model as a plain tool error.

   None of these wait and carry on.
3. **An app 5xx differs between the routes** (found in brief 5's branch review). On the direct route a 5xx fails the attempt. On the Gateway route it comes back as an `isError` that `APP_STATUS` doesn't match (it matches only "Client error"), so the model reads it as a tool error. Check 3 fails a difference caused by the route, so this one is fixed before check 3 runs.

## Choices the brief leaves open

1. **Threads carry the attempt's start time:** `CLM-xxxx/attempt-<id>-<started_at>`, where `started_at` is the time `start_claim` returns. A resumed attempt keeps its `started_at`, so it finds its own thread. A reseeded database never meets an old one. Without this, every future `reset --confirm` also needs `reset --agent`, and forgetting it fails silently. The `reset --agent` before the checks still runs, to clear brief 5's memory.
2. **A rate limit from the app or a Lambda target is transient on both routes.** It's handled like the model's rate limits: the dispatcher's `RetryPolicy` waits and carries on the same attempt, and a claim still throttled after its waits stays in progress.
   - The direct route raises `AppRateLimited` (an `AppError` subclass, added to `TRANSIENT`) for a 429.
   - The Gateway route raises it for "Client error … 429" and for the Gateway's text for a throttled Lambda target.
   - `record_step` waits and retries the same way before it gives up.

   I'll take the Gateway's exact texts from the AgentCore docs. If the docs don't give them, I'll take them from what phase 4 sees.
3. **An app 5xx fails the attempt on both routes.** The Gateway route reads the Gateway's server-error text into `AppError(5xx)`, as it already does for a 4xx, so the harness treats it as it does on the direct route.
4. **How I tell the two routes apart for check 3.** For each claim whose two copies were decided differently, I compare their steps from `/api/claims/{copy}` (tool by tool, with each error's text and each refusal), and their traces in Omni when the steps don't settle it. A difference is caused by the route when the first step that differs is a tool's name, an error's words or a refusal. A difference in what the model chose to call or decide, given the same answers, is the model's.
5. **Check 3 gets one rerun of the pair, with your OK, if the `right` counts differ by more than one** and no difference is caused by the route. A tiny evaluation is 10 claims (ADR 0004), so one claim's change of mind is 10%. A rerun costs about as much as the first pair.
6. **What each check spent** comes from two places:
   - **The app's records:** each run's model cost, and its tokens from the attempts' roll-ups. Check 1 has no run, so its cost comes from its attempt.
   - **The OpenRouter key's usage:** `GET https://openrouter.ai/api/v1/key`, read before phase 4 and after each check. It counts every call, the ones the app's records missed included.

   The AWS side is pennies: the Gateway's calls, the Lambdas' invocations and Aurora's ACU-hours for the time it's awake. I'll take it from Cost Explorer, filtered by `project=insureco`, a day after the checks.
7. **The budget.** Phase 1's set B runs cost about $0.10 for 50 claims. Phase 2's agent makes more calls per claim (its lookups and the security check), so I'll take the real cost per claim from check 1 and project the rest from it before check 2:
   - about 50 claims in set A, in checks 1 and 2;
   - 20 for the two tiny evaluations;
   - 50 for set B.

   That's about 120 claims, plus a rerun of check 3 if it needs one. I'll stop and ask if the projection is over $10.
8. **If check 4 misses the gate (right below 0.52, that is, fewer than 26 of 50):** I'll first look for misses caused by the platform: failed or left-for-a-handler copies, throttles, a route difference. I'll fix those and ask before rerunning. If the misses are the model's own judgment, I'll stop and report. Improving the agent is Phase 3's improver, not this slice.

## Design

No new modules. The fixes touch:

| Module | Change |
|---|---|
| `agent/harness.py` | `thread_of(attempt_id, started_at, claim_id)`. `TRANSIENT` gains `AppRateLimited` |
| `agent/app.py` | `AppRateLimited(AppError)`, raised for a 429. `record_step` retries with a wait on it |
| `agent/gateway.py` | `error_of` reads the Gateway's 429 and 5xx texts, and a throttled target's text, into the same errors the direct route raises |
| `backend/attempts.py` | `start_claim` returns the attempt's `started_at`, if it doesn't already |

Each fix keeps to its module: the app client raises, the routes translate, and the harness and dispatcher decide what's transient. No new way of calling a service.

## Phases

After each phase a fresh subagent reviews the diff against `docs/CODING-STANDARDS.md` and the brief, as `docs/PROCESS.md` says. I fix what it would block the merge for, tick the boxes here, update `docs/STATUS.md` and commit.

### Phase 1: What reading the code found

The three fixes above, with tests, against the stand-in Gateway and the in-process app. No AWS, no model.

- [x] pytest: after `reset` and `seed` on SQLite with a finished checkpoint left on the claim's first attempt, `insureco work` on that claim starts a fresh attempt and records a complete Decision. (With the old thread key, the claim reported the old checkpoint's decline while the app held no Decision.) A resumed attempt still finds its own thread.
- [x] pytest: a throttle that passes within the waits is waited out on both routes: a step is recorded once, and a Gateway tool call throttled four times then answered decides the claim on one attempt. A throttle that outlasts the waits, to a model tool, `start_claim` or `fail_claim`, leaves the attempt unclosed. The dispatcher carries the claim on as the same attempt, with no step repeated, or leaves it in progress.
- [x] pytest: the stand-in Gateway's "Client error … 429", in a graph node (`app___get_claim`) and in a model tool (`app___record_decision`), is the same rate limit as on the direct route.
- [x] pytest: an app 500 fails the attempt on both routes. Each keeps its own route's text: the app's `detail` direct, and the Gateway's "Server error: … 500 - …" through it. The model never reads either, so check 3 can't see the difference.
- [ ] Moved to phase 4: the Gateway's texts for an app 429 and 5xx, and for a throttled Lambda target, are confirmed against what the deployed Gateway answers. The AgentCore docs don't give them. A throttled context or memory Lambda still reaches the model as a plain tool error.
- [x] `make check` is green.

What the review found and what changed:
- The throttle wait was first only in the app's client, so on the Gateway route the model's tools weren't waited out. Now one helper, `waited_out` in `agent/app.py`, wraps both the app's client and the Gateway route's calls, and a step whose post was throttled through its waits is logged at once, not tried again.
- `settle` read a throttled `fail_claim` as "already closed", and `pick_up` read a throttled `get_claim` as "no Decision". Both now re-raise a transient error.
- The Gateway's status pattern now matches only "Client error" and "Server error".
- The thread key turns `started_at` to UTC, so Postgres's session timezone can't change it.
- Not changed: `finish_run` still logs a throttled finish, after the client's waits, rather than failing the run.

### Phase 2: The docs

Describe Phase 2 as built, before the checks, so the checks follow the docs. Phase 6 adds the results.

- **`docs/STATUS.md`:** what runs where (the app and the Lambdas on AWS, the worker on the laptop) and both routes. How to run it locally and deployed, the full command list, and brief 6's state.
- **`docs/TECH-STACK.md`:** what is in use now: Lambda with Mangum, Aurora, AgentCore Gateway with Cognito, CDK, ADOT and Omni. The current file is partly notes.
- **`data/README.md`:** it still describes Phase 1: a queue of 25 claims and `get_sample_data`. It changes to Phase 2's data: set A as the queue, set B held out, the security set, ten tiny claims per set (ADR 0004), and what `insureco seed` loads.
- **`CLAUDE.md`:** Phase 2 is built and deployed, and how to run it.

- [x] A reviewer subagent reads the four docs against the code and the briefs' README and finds no command, setting, stack or file name that differs. Its first pass found two problems, both fixed:
  - The worker command left out `opentelemetry-instrument`, without which it exports no traces.
  - The steps for the deployed stack left out running `db-init` again after the worker's first start.

  It also found 16 smaller points, all fixed but one: `docs/briefs/README.md` still says `reset --confirm <env>`, and the brief is left as written.
- [x] `make check` is green.

### Phase 3: Ready the deployed stack

Each step that changes AWS waits for your go-ahead.

- [x] `aws sso login --profile AIOps`. `cdk diff InsurecoDevApp -c env=dev -c reservedConcurrency=off` shows "There were no differences", so there is no deploy.
- [x] `insureco env pull --env dev`, then `insureco reset --agent` (checkpoints and memory on Aurora), `insureco reset --confirm insureco --env dev` and `insureco seed --env dev`. `GET /api/queue` then shows set A's 50 claims, all waiting.
  - Done. `env pull` needs `AWS_PROFILE=AIOps` and `AWS_REGION=us-east-1` in the shell: the default credentials are another account's, and it then reports "no AppUrl output". The seed inserted 101 claims. The queue's 50 were counted from the same seed in a throwaway SQLite file, before you signed in: the oldest is CLM-1001.
- [ ] You run `insureco set-password HND-01 --env dev` (question 2) and sign in on the Function URL.
- [x] The worker starts under ADOT, so its traces reach Omni for checks 3 and 6 (`AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true uv run --env-file .env --env-file .env.omni opentelemetry-instrument insureco worker`), on the Gateway route: it lists the 14 tools, gets a token, and the queue page says "through the Gateway".
  - Done. It got a Cognito token and passed the Gateway's tool check, which fails unless every expected tool is listed. uv can't parse `.env.omni`'s last line (`PYTHONPATH=…:$PYTHONPATH`) and warns; the lines above it load, and `opentelemetry-instrument` doesn't need it. The queue page's route label waits for your sign-in.
- [x] The OpenRouter key's usage is read and recorded here, as the baseline.
  - $11.915977 at 13:48 UTC on 13 Dec. Later readings: $11.916746 after check 1, $11.994118 after check 2, $12.011149 after run 2 (when the credit ran out), $12.107258 after run 4. In all $0.191281.

### Phase 4: Checks 1, 2 and 5 (the queue, through the Gateway)

Only with your go-ahead, after I show you the projected cost.

- [x] **Check 1:** `insureco work <the oldest waiting claim>` with `GATEWAY_URL` set records a complete Decision. Its steps show on the claim page, named `app___…`, `context___…` and `memory___…`. I record its cost and project the rest of the checks from it.
  - Passed. CLM-1001: approve, $420.00, section "Policy wording 3; Claims manual 5–6, 9", one attempt `decided` with its trace id, Payment `paid` (under $1,000). 17 steps, none in error: the security check, four `app___…` tools, ten `context___…` lookups, and the memory save. The model didn't call `memory___search_memory`: CUS-3001's memory was empty after the reset. Cost: the app records $0.001598 (33,377 input and 564 output tokens); OpenRouter's usage rose $0.00077. The other checks' ~95 claims project to about $0.15–0.50, far under the $10 line.
- [ ] **Check 2 (in part):** you start a dispatch with 25 claim agents from the queue page (question 2). Every one of the 49 remaining claims ends decided, waiting for sign-off, or left for a handler with its reason. None is still in progress, and none was failed by a throttle.
  - Not met as written: the dispatch ran at 2 claim agents, not 25. All 49 claims ended decided and none was failed by a throttle, but at 2 none could be. No later run reached 25 either (run 4 ran at 10).
- [x] **Check 2:** the dispatch's summary from `GET /api/dispatches/latest` matches its claims. I count approved, declined and referred, the payouts waiting for sign-off and the claims left for a handler from each claim's Decision and place, and each count equals the summary's.
  - Run 1, on the Gateway route, started by HND-01 at **2 claim agents, not 25**: the page sent 2. It ran 14:02–14:21 UTC and decided all 49 claims: 50 attempts, 49 decided and 1 failed. CLM-1317's first attempt ended after 13 tool calls with no `record_decision` ("The agent finished without recording a decision"); no step had an error, nothing was throttled, and attempt 2 referred it. The worker log shows no 429, no 5xx and no warning in 5,476 requests.
  - The summary matches the records. Approved 26, declined 9, referred 14, from each claim's one Decision. The 9 payments waiting for sign-off are exactly the 9 `held` Payments (CLM-1003, 1008, 1105, 1202, 1207, 1217, 1302, 1307, 1311), and the other 17 approvals are `paid`. Left for a handler: none, and no claim is without a Decision.
  - Cost: the app records $0.076564 (1,976,683 input and 31,081 output tokens); OpenRouter's usage rose $0.0784 since the baseline, check 1 included.
  - Not shown: 25 claim agents at once against the account's 10 concurrent Lambdas. The set B evaluation in check 4 runs at 25 instead, so the throttle handling meets real load.
- [x] **Check 5:** a claim from checks 1 or 2 approved over $1,000 shows as waiting for sign-off, with a "payment held" step. You sign it off from the claim page. Its Payment is then paid, with `signed_off_by` HND-01 and `signed_off_at` set, and the claim's place is decided. If no claim was held, I stop and ask.
  - Passed. CLM-1003, approved for $3,750.00 in run 1, had step 22 "Held for sign-off: $3,750.00 is over the $1,000.00 approval limit." You signed it off from its claim page. Its Payment is `paid`, with `signed_off_by` HND-01 and `signed_off_at` 14:30:56 UTC (the same instant as `paid_at`), and its place is `decided`.

### Phase 5: Checks 3 and 4 (evaluations)

- [x] **Check 3, Gateway:** a tiny set A evaluation on the Gateway route. Its run's route is `gateway`.
  - Run 2, at 3 claim agents (the page's default): `right` 0.6 (6 of 10), $0.0017 a claim ($0.0170 in all, failed attempts included). Two first attempts (CLM-1106-E2, CLM-1317-E2) failed when OpenRouter answered 402: the account's $12 of credit was spent. They were retried and decided. You added credit before run 3.
- [x] **Check 3, direct:** the worker is restarted with `GATEWAY_URL=` (empty means direct) and the other deployed settings kept. A second tiny set A evaluation runs, and its route is `direct`.
  - Run 3, at 3 claim agents: `right` 0.5 (5 of 10), no failed attempt, no Cognito or Gateway request in the worker's log, steps named without a target prefix.
- [x] **Check 3:** the two `right` counts differ by at most one claim. For each claim decided differently, the comparison in "Choices", point 4, finds no difference caused by the route. Each comparison is written here.
  - Passed: 6 and 5 differ by one claim. Eight claims got the same Decision on both routes. Two differed, and neither difference came from the route: no step on either route had an error, and the tool results the decisions rest on are the same.
  - **CLM-1217** (expected approve $1,335.90): Gateway approve $1,335.90, held for sign-off; direct refer. Both runs' `calculate_payout` returned the same nine lines, total $1,335.90 and `needs_sign_off: true`. The direct run referred *because* the payout needs sign-off, which is the model's mistake: an approval over the limit is held by the harness.
  - **CLM-1106** (expected approve $250): Gateway decline, direct refer, both wrong. Both read that a theft needs a police report and that none was made; one declined for it, the other referred. The Gateway run's decision came from its second attempt, after the 402.
- [x] **Check 4:** the worker goes back to the Gateway route, and a set B evaluation runs (no memory, as every evaluation). It scores `right` ≥ 0.52.
  - Passed. Run 4, set B, on the Gateway route, 15:14–15:18 UTC: `right` (the measures' `accuracy`, the mean of Phase 1's `is_right`) **0.76**, 38 of 50; decision accuracy 0.82, straight through 0.80, cost of mistakes $3,795.10, $0.0016 a claim ($0.0797 in all), 44 s a claim. All 50 claims decided on their first attempt; the worker log shows no 429, no 5xx and no warning. It ran at **10 claim agents**, not the 25 asked for: the run records what the page sent.

### Phase 6: Check 6, and the report

- [x] **Check 6:** a Logs Insights query on `aws/spans` (Transaction Search) finds the Gateway's `AuthorizeAction` spans for these runs' tool calls, each with its LOG_ONLY decision. I record one span's attributes here.
  - Passed, run on 14 Dec over 13:45–15:25 UTC on 13 Dec. There is no span named `AuthorizeAction`: the Gateway's policy spans are named `AgentCore.Policy.PartiallyAuthorizeActions`, and every tool call's own span carries its decision. The query:
    ```
    filter name = "AgentCore.Gateway.InvokeTool"
    | stats count(*) by `attributes.aws.agentcore.gateway.policy.mode`,
        `attributes.aws.agentcore.policy.authorization_decision`,
        `attributes.http.response.status_code`
    ```
  - 1,962 `PartiallyAuthorizeActions` spans, one per `ListTools`, all with `aws.agentcore.gateway.policy.mode` LOG_ONLY, `denied_tools` empty and the 14 tools in `allowed_tools`. Their `rpc.service` is the policy engine `insureco_dev_gateway_policies-yhpuxhuodc`.
  - 1,963 `AgentCore.Gateway.InvokeTool` spans, all LOG_ONLY. 1,959 have `aws.agentcore.policy.authorization_decision` LOG_ONLY_ASYNC and status 200. The other 4 are tools that answered with an error the model reads (`errorType` "user": 2 `app___record_decision`, 2 `context___lookup_term`), which carry no decision; none is a refusal.
  - In run 4's trace each `PartiallyAuthorizeActions` span is a child of a `ListTools` span. No policy span sits under `InvokeTool`: in LOG_ONLY a call's check runs asynchronously (`LOG_ONLY_ASYNC`), which names the mode, not an allow or a deny. So no span shows an allow or deny for a single call.
  - One span, run 4's `app___pay_claim` (trace `6b1eb63b5f283b3b32b99ab334fd22e2`, the worker's trace for the run): `tool.name` app___pay_claim, `url.path` tools/call, `aws.agentcore.gateway.policy.mode` LOG_ONLY, `aws.agentcore.policy.authorization_decision` LOG_ONLY_ASYNC, `http.response.status_code` 200, `latency_ms` 180, `aws.cost.total` 0.000005.
- [x] `insureco env clear` takes `.env` back to local mode, and the worker is stopped.
  - Done after check 4. Check 6 and the rest of this phase followed on 14 Dec.
- [x] `docs/STATUS.md` records Phase 2 as switched over (or what's left, if a check failed), with each check's result.
- [x] The branch is reviewed against `main` and `make check` is green.
  - A fresh review of all of brief 6 (`53b5f17..HEAD`) found one blocking issue and seven others, all acted on:
    - Blocking: STATUS and CLAUDE.md called all six checks passed, but check 2 never ran at N=25. Both now say check 2 passed only in part.
    - The thread key wasn't in UTC, though phase 1's notes and STATUS said it was: the review fix never landed. `thread_of` now turns `started_at` to UTC, with a test.
    - `StepRecorder`'s throttled branch was never run by a test. A test now throttles a step past the waits.
    - Check 6's row now says the spans are not `AuthorizeAction` and that `LOG_ONLY_ASYNC` is a mode, not a decision. The span tree confirms one policy span per `ListTools`.
    - The $0.19 now has its OpenRouter readings here, and run 2's cost a claim was wrong by ten ($0.0170 for $0.0017).
    - STATUS's stale branch and "waits to be merged" lines are fixed.
    - Left as is: the Gateway's 429 and 5xx texts are still assumed (STATUS says so).
- [ ] The report covers four things:
  - each check's result;
  - what the runs spent, by check, from the app's records and from the OpenRouter key's usage, and the AWS side;
  - every fix made;
  - what the reviews found.

## Not in this slice

Phase 3. The real Cedar policy and ENFORCE. Hardening the public URL and Aurora's network access. Alembic. Improving the agent's judgment, if check 4 misses on the model's own decisions.
