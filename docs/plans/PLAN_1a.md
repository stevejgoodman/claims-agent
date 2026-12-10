# Plan: Brief 1a, the agent-facing app

Branch: `phase2-1a-agent-facing-app`, from `main`. Tests only. Nothing calls a model, AWS or the network.

## Questions settled before building

The brief, read against brief 2's harness flow, conflicts with itself in three places. The user accepted all three recommendations below on 2026-12-10.

1. **Steps after the attempt closes.** 1a says `record_step` works "while the attempt is open", and that the app closes the attempt when it records a decline or referral, or when it pays or holds a Payment. But brief 2 has the harness record two steps after that point: the memory save, which comes after any Decision, and "payment held", which comes after `pay_claim`. Under 1a's rule both would get a 409. **Recommendation:** `record_step` (and only `record_step`) also takes steps for the claim's latest attempt once it has **decided**. A claim with no attempts, or whose latest attempt **failed**, still gets a 409. Repeated step ids keep this safe.
2. **`pay_claim` called twice.** 1a says any of the six operations gets a 409 on a claim without an open attempt. But paying or holding a Payment closes the attempt, so the second call the "Done when" asks for ("returns the state and pays nothing") would get a 409 instead. **Recommendation:** `pay_claim` answers a Payment that is already **paid** or **held** with that Payment's state, before it checks for an open attempt. A **pending** Payment still needs an open attempt.
3. **Marking a claim as an evaluation copy.** The table puts "the source claim id for evaluation copies" in brief 1b, but 1a's `get_claim_history` has to tell a copy apart, and a test has to make one. **Recommendation:** 1a adds the nullable `claims.source_claim_id`. Brief 1b adds only `run_id`.

## Design

### Modules in `src/backend/`

| Module | What it's for | Depends on |
|---|---|---|
| `enums.py` | The glossary's fixed sets of values: `LabeledSet`, `Place`, `AttemptState`, `DecisionKind`, `PaymentState`, `StepKind` | — |
| `database.py` | The one `MetaData`, every table (states as checked enums, times read back in UTC), `engine()` (`DATABASE_URL` → Postgres in schema `app` with psycopg and a pool of at most 4 that waits up to 120 s; unset → `.local/app.db`, with SQLAlchemy's pysqlite SAVEPOINT recipe), `now()`, and `insert_if_absent(db, table, rows, key)`, the one way to insert if absent on either dialect | `enums` |
| `places.py` | `in_queue` (set A's claims, never copies), the one `place` SQL expression, `queue()` and `place_of()`. Brief 1b's dispatch reuses them | `database`, `enums` |
| `context_files.py` | Where `context/` is, the plans read from `context/plans.yaml`, and the claims manual's version from `context/claims_manual.md`'s front matter, each read once | — |
| `money.py` | `cents()` (to the cent, halves up), `dollars()` (`$1,250.00`), and `Dollars`, the input type rounded to the cent | — |
| `payout.py` | Phase 1's payout rules, moved here: `Line`, `Benefit`, `Calculation`, `work_out_payout(policy, benefit, lines, paid_by_others, approval_limit)`. Phase 1's `APPROVAL_LIMIT` constant is gone | `context_files`, `money` |
| `settings.py` | `APPROVAL_LIMIT` (the setting's name, written once) and `approval_limit(db)`: the latest `setting_changes` row for that name | `database` |
| `labeled_sets.py` | Phase 1's `load_all` and `split_ab(seed=42)`, moved out of `src/agent/data.py` (which brief 2 replaces), the security set from `data/security/`, and `read_json` for `data/` | — |
| `seed.py` | `seed(engine)`, insert-if-absent by natural id, and `reset(engine)`. `starting_approval_limit()` reads `data/company.json` | `database`, `enums`, `labeled_sets`, `settings` |
| `cli.py` | `insureco` with `seed` and `reset --confirm <env>` (argparse) | `database`, `seed` |
| `models.py` | The Pydantic request and response models: claim, policy, earlier claim, Decision, Payment, `PaidClaim`, attempt, step, and the bodies | `enums`, `money`, `payout` |
| `errors.py` | The app's errors, each status code written once (404 not found, 409 conflict, 422 falls short), and the handler that answers FastAPI's own validation errors in plain sentences | — |
| `dependencies.py` | `Database`: one transaction per request, committed before the response is sent | `database` |
| `reads.py` | What the agent reads: `find_claim` (404), the claim with its Decision and Payment, the policy record, and the history | `database`, `enums`, `errors`, `models`, `places` |
| `calculations.py` | Working out a Calculation for the claim's policy, keeping it against its attempt, and finding the attempt's latest | `database`, `models`, `payout`, `reads`, `settings` |
| `attempts.py` | `open_attempt(db, claim)` (raises a 409), starting or resuming, failing, closing, and adding a model call to the attempt's totals. Every change is a conditional update on `state = 'unclosed'` | `database`, `enums`, `errors`, `models`, `places`, `reads` |
| `records.py` | The section 14 checks, each a 422 whose message names section 14 and what's missing (as Undercover's `records.py`) | `enums`, `errors`, `models`, `money` |
| `decisions.py` | Recording a Decision (with its pending Payment for an approval), and paying: the pending → paid or held conditional updates | `attempts`, `calculations`, `context_files`, `database`, `errors`, `money`, `reads`, `records`, `settings` |
| `steps.py` | Recording a step on the latest unclosed or decided attempt, locked while it is numbered, ignoring an id it already has | `attempts`, `database`, `enums`, `errors`, `models`, `reads` |
| `agent_key.py` | The router's `X-API-Key` guard: accepts `AGENT_DIRECT_KEY` or `AGENT_GATEWAY_KEY`, compared with both in constant time, read from the environment on each request with no database read, and logs the request and which key it used | — |
| `gateway_openapi.py` | `OPERATIONS` (the six operationIds) and `gateway_openapi(app, server_url)`: an allow-listed `get_openapi` with the security schemes removed and `servers` set. Brief 5 calls it at synth | — |
| `api_rules.py` | Undercover's `rule_breaks(schema)`, unchanged | — |
| `agent_routes.py` | The `/agent` `APIRouter`, guarded by `agent_key`: the six tool operations, the three harness operations beside `start_claim`, and `GET /agent/openapi.json`. Each route is thin and calls the modules above | most of the above |
| `main.py` | The `FastAPI` app with logging at INFO, the validation-error handler and the `/agent` router. There's no lifespan, so it never seeds itself | `agent_routes`, `errors` |

Dependencies only point down the table, and no module imports `agent` or `evals`. Phase 1 imports `backend.payout` and `backend.labeled_sets` until brief 2 retires it.

### Decisions on the open choices

- **Where the A/B split lives.** It moves into `backend/labeled_sets.py`, as the payout rules do. Brief 2 replaces `src/agent/`, so a `seed` that imported `agent.data` would break. Phase 1's `agent/data.py` and `tests/conftest.py` import the split from its new home.
- **The approval limit in Phase 1 code.** `work_out_payout` and `evals/checks.py` (`rule_violations`, `around_limit`) take the limit as an argument. Phase 1's agent, experiments and tests pass `starting_approval_limit()`, so the number $1,000 is written only in `data/company.json`.
- **No optional inputs in `Line`.** `quantity` also loses its default, as `paid_by_others`, `nights` and `hours` do, because `rule_breaks` would flag it otherwise. Phase 1's tool schema changes to match. No Phase 1 live eval runs here.
- **Glossary words.** In the moved payout code, the TypedDict `Step` becomes `CalculationLine` and `Payout` becomes the `Calculation` model, because "Step" means something else in the glossary.
- **Every claim is stored, and the queue is set A.** Set B's 50 claims and CLM-1901 go in `claims` too, so brief 1b can copy them. The queue is set A's members with no `source_claim_id`. `start_claim` refuses (409) any claim that is neither in the queue nor an evaluation copy, so nothing works an original held-out claim. It also refuses a decided claim and one left for a handler.
- **One unclosed attempt per claim** is enforced by a partial unique index on `attempts(claim_id) WHERE state = 'unclosed'`, which works on both SQLite and Postgres, so two `start_claim`s racing can't open two.
- **Attempt numbers** count up from 1 per claim. **Step numbers** are assigned by the app (the next number in the attempt). The step's time is the app's.
- **Step body:** `{step_id, kind, line, sources, result, error}`. Every field is required, and `result` and `error` can be null. `kind` is one of `security_check`, `tool_call`, `lookup`, `memory_search`, `memory_save`, `refusal`, `payment_held`, `attempt_failed`. A `security_check` step also sets the attempt's `security_check` column to its line.
- **`start_claim` body:** `{agent_version, trace_id}`. Brief 1b adds the run.
- **The history's queue claims** use the earlier-claim shape: `filed_on` is `submitted_on`, `outcome` is the Decision (`approved`, `declined`, `referred`), and `amount_paid` is the Payment's amount when it is paid, otherwise 0.
- **`pay_claim`'s amount** must equal the Payment's amount, or it gets a 422 naming the right amount, so a call can't slip a smaller figure past the Gateway policy. A held answer is a 200 with `payment.state = "held"` and the message "Held for sign-off: $1,500.00 is over the $1,000.00 approval limit." The answer is the claim plus a one-line `message` (`PaidClaim`).
- **`expected_decisions`** has columns for the decision, the payout, the calculation and the reason, and `tags` (JSON) holds the rest of the handler's record (reference, difficulty, needs, tiny, …).
- **Money** is `Numeric(12, 2, asdecimal=False)`, and every amount goes through `cents()`. Times are UTC `DateTime(timezone=True)`.
- **`reset --confirm <env>`:** `<env>` must name the database being dropped: `local` for the SQLite file, or the Postgres database's name from `DATABASE_URL`. A reset typed for one database can't drop another.
- **The Gateway file's server URL** is the request's base URL when served from `GET /agent/openapi.json`. Brief 5 passes its own.
- **Packaging.** Add a `[build-system]` (hatchling) packaging `src/backend`, `src/agent` and `src/evals`, so `[project.scripts] insureco = "backend.cli:main"` installs. `[tool.uv] default-groups = ["dev", "server"]` makes `uv sync` give `make check` everything. Add `pyyaml` to `server` and `ty` to `dev`. Add a `.python-version` of 3.12 (`TECH-STACK.md`).
- **Lint and type-check scope.** Pointing ruff and ty at `src/` and `tests/` turns up 498 ruff findings and 21 from ty, mostly in Phase 1 modules that brief 2 deletes. The brief omits those modules from coverage, and this plan excludes the same list from ruff and ty too, so effort isn't spent on code that is about to go: `src/create_datasets.py`, `src/agent/{agent_factory,context,data,memory,prompts,runner,tools}.py`, `src/evals/{configs,experiment,goldens,optimize}.py` and their tests. The modules that stay (`scoring.py`, `checks.py`, `metrics.py`, their tests and `tests/conftest.py`) are fixed to pass. Ruff keeps Undercover's rule set and its default line length.
- **The pre-commit hook** is a versioned `.githooks/pre-commit` running `uv run ruff check`, `uv run ruff format --check` and `uv run ty check`, turned on by `make hooks` (`git config core.hooksPath .githooks`). That's the same commands as `make check`, with no extra tool.
- **Tests move** into folders by package: `tests/backend/`, `tests/evals/` (kept), and `tests/agent/` (Phase 1, deleted in brief 2). Backend tests use a temporary SQLite file through a `Database` dependency override, and set the two keys with `monkeypatch`. Nothing reads `.env`.

### Against Undercover (`week3day3-end`)

| Choice | Undercover | This plan |
|---|---|---|
| Paths | `/api/claims/{id}`, plus `/api/policies/{id}` and `/api/customers/{id}/history` | Everything is keyed by claim under `/agent/claims/{claim_id}/…` (brief) |
| Over-limit payment | `pay_claim` 403s, then the harness calls `hold_payment` | The app holds it in `pay_claim` and answers with success (brief, ADR 0003) |
| Decision and Payment | One record each, with a status column | Both are unique per claim, and the place is derived (brief) |
| Section 14 messages, `api_rules`, the OpenAPI builder | `records.py`, `api_rules.py`, `agent_api.document` | The same, plus a `server_url` argument (brief) |
| Calculation | The claim's latest, replaced each time | Every one is kept against its attempt, and the latest counts |
| Key guard | One key, `the_agent` dependency | Two keys on one router, and the app logs which was used (brief) |
| Seeding | At startup when empty | Only `insureco seed` (brief) |

## Phases

### Phase 1: The project's checks (brief step 1)

`pyproject.toml` (src and tests paths, the excludes and coverage omits above, build system, script entry, groups, `ty`), `.python-version`, moving the tests, the lint and ty fixes in kept code, `Makefile` (`check`, `dev`, `hooks`), `.githooks/pre-commit`, and `.github/workflows/check.yml` in place of `evals.yml`. `make dev` starts `uvicorn backend.main:app --port 8000` on a bare `main.py` for now.

- [x] `make check` exits 0, and its output shows ruff, ruff format, ty and pytest passing, with coverage ≥ 80%
- [x] `make check` passes with `.env` moved aside and the network off (no reads of either)
- [x] After `make hooks`, committing a staged file with a lint error is refused by the hook, and a clean commit goes through
- [x] `evals.yml` is gone. `check.yml` runs `uv sync --frozen` then `make check`, and references no secrets
- [x] `uv run insureco --help` runs

### Phase 2: The tables and the derived place (brief step 2)

`database.py`, with every table in the brief's list plus `claims.source_claim_id`, the unique constraints on `decisions.claim_id` and `payments.claim_id`, the partial unique index on unclosed attempts, and `insert_if_absent`. `places.py`, with `place` and `queue()`.

- [x] A test creates every table on SQLite
- [x] A test compiles the metadata for Postgres and checks every table sits in schema `app` and the partial index has its `WHERE`
- [x] Place tests, one for each case in order of precedence: held → waiting for sign-off; unclosed → in progress; a Decision (including a referral) → decided; two failed → left for a handler; one failed → in progress; none → waiting. Each takes precedence over the next
- [x] A second unclosed attempt on a claim raises an `IntegrityError`

### Phase 3: Seeding (brief step 3)

`labeled_sets.py` (with Phase 1's imports pointed at it), `seed.py`, and `cli.py`'s `seed` and `reset`.

- [x] Seeding twice leaves every table's rows the same as after the first
- [x] `queue()` is set A's 50 claims, every one waiting, and no set B or security claim is in it
- [x] Sets A and B have 50 members and 10 tiny each, and the security set has CLM-1901. Each set's expected decisions match its members
- [x] Every set B and security claim's policy and customer is loaded. The handlers' `can_sign_off_over_limit` matches `can_approve_over_limit`. The approval limit is 1000 with no `changed_by`
- [x] `insureco seed` against a temporary `DATABASE_URL`-less run (`.local/`) prints what it inserted. A second run inserts nothing
- [x] `insureco reset --confirm local` drops the tables, and `--confirm wrong` refuses and drops nothing

### Phase 4: The key, starting a claim, the reads and the payout (brief steps 4.1–4.2 and 5.1, and `start_claim`)

`agent_key.py`, the `/agent` router in `agent_routes.py`, `attempts.py`, `start_claim`, `get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, the move of `payout.py` (reading `context/plans.yaml`, `approval_limit` from settings), `settings.py`, `context_files.py`, `money.py`.

- [x] Both keys work, and no key and a wrong key each get a 401. The log names which key was used
- [x] `start_claim` opens attempt 1 with its version and trace id. Called again, it returns the same unclosed attempt with the new trace id. It gets a 409 for a decided claim, for one left for a handler, and for a set B original
- [x] The three reads, before `start_claim`, get a 409 whose detail is a plain sentence. After it they return the claim and the policy, and an unknown claim gets a 404
- [x] History returns the seeded earlier claims plus the customer's other decided queue claims. For a copy made in the test it returns only the seeded ones
- [x] `calculate_payout` matches Phase 1's results on Phase 1's payout test cases. `needs_sign_off` follows the setting: a test changes the limit and the answer changes. Each Calculation is kept against the open attempt
- [x] Phase 1's tests pass with `backend.payout`, and `src/agent/payout.py` is gone

### Phase 5: Decisions and Payments (brief steps 4.3–4.7)

`records.py`, `decisions.py`, `record_decision`, `pay_claim`.

- [x] Each section 14 shortfall gets a 422 whose detail names section 14 and what's missing: a blank reason, a blank section, a blank `decided_by`, an approval paying 0, a decline paying something, a referral paying something, an approval with no Calculation in this attempt, and an approval whose payout isn't the latest Calculation's
- [x] A complete approval: the Decision carries the Calculation, its time and manual version `2026.2`, and a pending Payment exists. Paying it at or under the limit makes it paid and closes the attempt as decided. The place is decided
- [x] A decline, and a referral with `decided_by` the security check (after a `security_check` step), each close the attempt and create no Payment
- [x] An approval over the limit: `pay_claim` answers 200 held, the attempt closes, and the place is waiting for sign-off
- [x] `pay_claim` twice (paid, and held) returns the state the second time and pays nothing. A wrong amount gets a 422. With no approval it gets a 409
- [x] A second `record_decision` gets a 409. A Calculation from an earlier attempt doesn't satisfy a new attempt's approval

### Phase 6: The harness-only operations and the Gateway's file (brief steps 5.2–5.3), then the whole-branch review

`fail_claim`, `record_model_call`, `record_step` (`steps.py`), `gateway_openapi.py`, `api_rules.py`, `GET /agent/openapi.json`. Then the review of the whole branch against `main`, the fixes it calls for, and the final `make check`.

- [x] `fail_claim` closes the attempt as failed with its error. One failure leaves the place in progress, two leave it for a handler, and failing with no open attempt gets a 409
- [x] `record_model_call` adds up tokens and cost across calls on the attempt
- [x] `record_step` records with the next number. A repeated step id is ignored and leaves one row. A `security_check` step sets the attempt's result. With no attempt it gets a 409. Steps after a decided attempt follow the answer to question 1
- [x] The served file has exactly the six operations, each with an operationId and a one-line description, `rule_breaks` returns `[]`, it has no security schemes or header parameters, `servers` is the given URL, and `pay_claim`'s body requires `amount`
- [x] `rule_breaks` over the app's whole `/agent` schema (harness operations included) returns `[]`
- [x] `GET /agent/openapi.json` with no key gets a 401
- [x] The whole-branch review is done and fixed, and `make check` is green

**Live check:** none. The brief makes this slice tests only.

After the build I'll ask you to make "check" the required status check on `main` in place of "Evals on set A".
