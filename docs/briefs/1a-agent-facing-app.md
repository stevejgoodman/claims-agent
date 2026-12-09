# Brief 1a: The agent-facing app

Read first: [the briefs' README](README.md), [ADR 0003](../adr/0003-payment-is-a-separate-harness-call.md), [ADR 0004](../adr/0004-labeled-sets-are-phase-1-a-b-split.md), [ADR 0005](../adr/0005-steps-and-model-calls-are-otel-traces.md) with [ADR 0007](../adr/0007-steps-a-handler-sees-are-app-records.md).

## Where we're heading

InsureCo's app becomes the system of record: claims, policies, customers, Decisions and Payments, with every agent operation keyed by claim and checked by the app on both routes. This slice builds the part of `src/backend/` the agent uses, on SQLite, with tests only. Brief 1b adds what handlers use, and runs. Nothing in this slice calls a model or AWS.

## Step 1: The project's checks

1. `pyproject.toml` points ruff, ty, pytest and coverage at `src/` and `tests/` (it still names Phase 1's `backend/` and `agent/` folders). The `dev` group gains `ty`. Coverage has `fail_under = 80`. Phase 1's code covers 76% today: omit `src/create_datasets.py` (superseded by `seed`) and the Phase 1 modules brief 2 deletes from coverage, so the minimum measures code that stays.
2. A git pre-commit hook runs ruff (lint and format) and ty, as `docs/CODING-STANDARDS.md` asks.
3. A `Makefile` with `make check` (see `docs/PROCESS.md`) and `make dev`, which for now starts the app with uvicorn on port 8000.
4. `.github/workflows/evals.yml` is Phase 1's paid gate on set A, and Phase 1's agent is retired in brief 2. Replace it with `check.yml`, which runs `make check` on every pull request to `main` and needs no secrets. Tell the user to make "check" the required status check on `main` in place of "Evals on set A".

Done when: `make check` is green, and a commit runs the hook.

## Step 2: The tables

SQLAlchemy Core, one metadata, on SQLite and on Postgres (where the tables sit in schema `app`). `DATABASE_URL` unset means a SQLite file in `.local/`.

| Table | Key | Holds |
|---|---|---|
| handlers | `HND-…` | name, email, role, `can_sign_off_over_limit` (1b adds the password hash) |
| customers | `CUS-…` | contact fields; address as JSON |
| earlier_claims | surrogate | the seeded `previous_claims` of each customer |
| policies | `POL-…` | plan, purchase date, status; add-ons, trip and travelers as JSON |
| claims | `CLM-…` | `submitted_on`, `claim_type`, `amount_claimed`, policy, customer as columns; story; items and documents as JSON (1b adds `run_id` and the source claim id for evaluation copies) |
| labeled_set_claims | (set, claim id) | membership of set A, set B or the security set, and the tiny flag |
| expected_decisions | (set, claim id) | the handler's decision, payout, calculation, reason and tags |
| attempts | surrogate | claim, run (nullable), number, state (unclosed / decided / failed), error, `agent_version`, `trace_id`, start and end, tokens and cost, the security check's result |
| calculations | surrogate | attempt, claim, lines as JSON, total, `needs_sign_off` |
| decisions | surrogate, **unique claim** | decision, payout, calculation, section, reason, `decided_by`, when, the claims manual's version |
| payments | surrogate, **unique claim** | amount, state (pending / paid / held), signed off by, signed off at, paid at |
| setting_changes | surrogate | append-only: name, value, changed by (a handler, or none for the seed), changed at. The current value is the latest row |
| steps | the step's own id | attempt, number, time, kind, one line of what happened, sources (a lookup's files, each with its system, owner and review date), the tool's result or error |

- Only handler routes and the scorer read `expected_decisions`. No `/agent` route touches it, and it is never copied with a claim.
- There's no table for model calls: they're OTel spans, and attempts keep the roll-ups.
- A claim's **place** is derived, never stored. The first check that matches wins: a held Payment → waiting for sign-off; latest attempt unclosed → in progress; a Decision exists (referrals included) → decided; two failed attempts → left for a handler; one failed attempt → in progress; no attempts → waiting. Write it once, as a query the queue and the dispatch's claim choice both use.

Done when: tests create the tables on SQLite and check the derived place for each case above.

## Step 3: Seeding

1. `insureco seed` creates the tables and inserts, insert-if-absent by natural id: the handlers (from `data/handlers.json`, `can_sign_off_over_limit` from `can_approve_over_limit`), every customer, policy and earlier claim, set A's 50 claims as the queue, the three labeled sets' membership with the tiny flag (the decisions' `tiny` tag) and their expected decisions, and the approval limit from `data/company.json`.
2. Set A and set B come from Phase 1's `split_ab(seed=42)` over all four sources (base, harder, even_harder, held_out), 50 claims each. The security set is CLM-1901 from `data/security/`. Set B's and the security set's claims are not in the queue, but their policies and customers are loaded so evaluation copies can read them.
3. Plans and the two documents stay in `context/`. The claims manual's version comes from there.
4. The seed's `status` field is dropped: places are derived.
5. The app never seeds itself at startup. `insureco reset --confirm <env>` drops the app's tables.

Done when: seeding twice gives the same rows; tests check the queue is set A's 50 claims and that no set B claim is in it.

## Step 4: The six operations the model's tools use

Every operation is under `/agent/claims/{claim_id}/…`, keyed by claim. The app works out the policy, the customer and the single unclosed attempt from the claim, and accepts none of them from the caller. Any claim without an open attempt gets a 409.

| operationId | Route | Body | Returns |
|---|---|---|---|
| `get_claim` | `GET /agent/claims/{claim_id}` | — | the claim |
| `get_policy` | `GET /agent/claims/{claim_id}/policy` | — | the policy |
| `get_claim_history` | `GET /agent/claims/{claim_id}/history` | — | the customer's seeded earlier claims plus their other decided queue claims; for an evaluation copy, only the seeded earlier claims |
| `calculate_payout` | `POST /agent/claims/{claim_id}/payout` | `{benefit, lines, paid_by_others}` | the Calculation, kept against the open attempt |
| `record_decision` | `POST /agent/claims/{claim_id}/decision` | `{decision, payout, section, reason, decided_by}` | the claim |
| `pay_claim` | `POST /agent/claims/{claim_id}/payment` | `{amount}` | the claim, with its Payment's state |

1. **Payout rules:** Phase 1's `src/agent/payout.py` moves into the app and reads the plans from `context/plans.yaml`; Phase 1's agent imports it from there until brief 2 retires that agent. Its `APPROVAL_LIMIT` constant goes: `needs_sign_off` compares with the approval limit setting.
2. **No optional inputs**, nested models included: `paid_by_others`, `nights` and `hours` are required, and 0 when they don't apply.
3. **Section 14:** `record_decision` refuses a record that falls short with a 422 whose message names section 14 and what's missing: a blank reason, section or `decided_by`, an approval that pays nothing, a decline or referral that pays something, or an approval whose payout isn't the total of this attempt's latest Calculation. The app adds the Calculation, when, and the claims manual's version.
4. **A Decision is unique per claim.** A second one gets a 409.
5. **Payments:** recording an approval also creates one **pending** Payment. `pay_claim` pays it when the amount is at or under the approval limit (pending → paid), and holds it over the limit (pending → held, answering "held for sign-off" with success, not an error). If it's already paid or held, it returns the state and pays nothing. Each state change is a conditional update, so no retry, restart or race can pay twice.
6. **The app closes attempts itself:** on a decline or referral when the Decision is recorded, and on an approval when its Payment becomes paid or held.
7. **Errors:** 422 a section 14 shortfall, 409 no open attempt or already decided, 404 not found, 403 a refusal. Every `detail` is a plain sentence the model can read.

Done when: tests cover each operation, each section 14 refusal, a complete approval with its Calculation, a decline, a referral by the security check, a held Payment, `pay_claim` called twice, and history for a copy (using a copy made directly in the test).

## Step 5: The harness-only operations and the agent key

1. **The agent key:** every `/agent` route sits on one router guarded by `X-API-Key`, which accepts `AGENT_DIRECT_KEY` or `AGENT_GATEWAY_KEY`, checked in memory with no database read. Both keys have the same rights. The app logs which key each request used.
2. **Harness-only operations**, on the same router and never in the Gateway's file:
   - `start_claim`: opens a new attempt with its `agent_version` and trace id, or returns the unclosed one (with its trace id updated) so the harness can resume it.
   - `fail_claim`: closes the attempt as failed, with its error.
   - `record_model_call`: adds one model call's tokens and cost to the attempt's totals.
   - `record_step`: records one step while the attempt is open. A step's id is made by the harness from the checkpoint and the step's position, and the app ignores an id it already has. A step of kind `security_check` also sets the attempt's security check result.
3. **The Gateway's OpenAPI file:** one function builds it from the app's own routes: an allow-list of the six operationIds, with security schemes removed. `GET /agent/openapi.json` serves it behind the agent key. Brief 5 calls the same function at synth, so it takes the server URL as an argument.

Done when: tests cover each harness operation, both keys, a request with no key or a wrong one (401), a repeated step id, and undercover's `api_rules` checks on the file: exactly the six operations, each with an operationId and a one-line description, no optional inputs and no header parameters.

## Live check

None. This slice is tests only.

## Not in this slice

Runs, evaluation copies, sign-in, settings changes, scoring and the `/api` router (brief 1b). The worker (brief 2). Anything on AWS.

## Undercover reference

At `week3day3-end`: `backend/main.py` (the operations), `backend/records.py` (section 14 messages), `backend/agent_api.py` (the OpenAPI file), `backend/api_rules.py` and its tests, `backend/database.py` (tables and seeding). Ours departs where this brief says: claim-keyed paths, the app holding over-limit payments, unique Decisions and Payments, and derived places.

Background: [What does the backend's data model hold?](https://github.com/stevejgoodman/claims-agent/issues/14), [Which operations does the app expose to the agent and the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/15), [What policies does the Gateway enforce, and how are refusals handled?](https://github.com/stevejgoodman/claims-agent/issues/12).
