# Plan: Brief 4b, AWS app

Branch: `phase2-4b-aws-app`, from `main` after 4a's merge. Agreed at review: `make check` skips bundling (point 1 below), and phase 6 runs `db-init` once more (point 6). Nothing in the build creates, changes or deletes AWS resources until phase 6, and I ask before that and before any `git push`. Tests never use AWS, a network or `.env`.

## Context

The app moves to one Lambda behind a public Function URL (ADR 0008), on the Aurora cluster 4a built (ADR 0009), in a new CDK stack `insureco-dev-app` (ADR 0010). The worker stays on the laptop and reaches the deployed app and Aurora through settings that `insureco env pull` writes into `.env`.

## What's already built

Some of the brief is already in the code, so this slice only checks it:

- **Step 1.3, timeout and retry:** `insureco.connect.connect` (30 s, one retry) is on the app's engine since 4a. `NullPool` is still to do.
- **Step 1.5, when deployed:** `backend.environment.deployed()` reads `AWS_LAMBDA_FUNCTION_NAME`. `make_app` already turns off `/docs`, `/redoc` and `/openapi.json`, and `allowed_origin` already compares `Origin` with `https://` + `Host` (from 1b).
- **Step 3.3, the worker on Aurora:** `agent.persistence` already opens `PostgresSaver` and `PostgresStore` and runs `setup()` when `AGENT_DATABASE_URL` is set (from brief 2).
- **Mangum** is already in the `server` group.

## Things I found that you should know first

1. **`make check` can't run the brief's bundling.** Bundling runs `npm ci` and `uv pip install`, which need the network, and `docs/PROCESS.md` says the checks need none. CDK skips bundling for stacks not named in its `aws:cdk:bundling-stacks` context, which the CLI won't take from `-c`. So `make check` passes `-c bundle=skip`, which `infra/app.py` turns into that context set to `[]`, and the tests set it directly. The stack still synths with all its settings, with a placeholder hash for the unbuilt asset. `bundle=skip` is for synth only: a deploy with it would upload no wheels. Bundling runs for real only in `cdk synth`/`diff`/`deploy` from the laptop. I run a real bundle once in phase 2 to check it.
2. **The role URL secrets hold the laptop's absolute path to the CA bundle** (4a's choice 4). On Lambda that path doesn't exist, and libpq prefers the URL's `sslrootcert` to `PGSSLROOTCERT`. I fix this where the URL is read, not where it's written, so 4a's secrets can stay as they are: one function, `insureco.connect.with_ca_bundle(url)`, replaces `sslrootcert` with the bundle's path next to the code that's running. It has three callers: the Lambda, `env pull` and `--env dev`.
3. **The zip has to keep the repo's layout.** The app finds `dashboard/dist`, `context/` and the CA bundle at `Path(__file__).parents[2]`, so its packages have to sit under `src/`, with `context/`, `dashboard/dist` and `infra/certs/` beside it. Lambda puts only `/var/task` on `sys.path`. So the zip holds the wheels at its root and our code under `src/`, and the function sets `PYTHONPATH=/var/task/src:/var/runtime`. Lambda lets a function set `PYTHONPATH`; I keep `/var/runtime` in it because that's the runtime's own default. The alternative was to rewrite the three path constants to look in two places, which is more code for the same result.
4. **Only `evals/__init__.py` and `evals/scoring.py` go in the zip**, not all of `src/evals`. `metrics.py` imports DeepEval, which isn't in the `server` group, and the app imports only `scoring`.
5. **Reserved concurrency of 10 needs an account limit of at least 110**, because Lambda keeps 100 unreserved. New accounts sometimes start at 10. Phase 6 begins by reading `GetAccountSettings`, which changes nothing. If the limit is too low, I stop and ask you; the fix is a quota request.
6. **The worker's memory role needs one more `db-init`.** After the worker first runs `setup()` on Aurora in phase 6, `insureco_memory` gets `SELECT` on the store tables only when `db-init` runs again (4a's choice 2). Brief 5 is the first slice that needs it. I'll run it in phase 6 if you agree, since it's free and idempotent.

## Choices the brief leaves open

0. **The wheels are for `aarch64-manylinux_2_28`, not the brief's `aarch64-manylinux2014`.** Found while building phase 2: `argon2-cffi-bindings` 26.2.0, which the app's password hashing needs, publishes no `manylinux2014` arm64 wheel. Lambda's `python3.12` runs on Amazon Linux 2023, whose glibc 2.34 covers 2.28.

1. **Secret names are written once, in `src/insureco/names.py`**, which the CDK app and the code both import. `secret_name` moves there from `infra/data_stack.py`. The agent keys are `insureco-<env>/agent-key/direct` and `insureco-<env>/agent-key/gateway`.
2. **The Lambda reads secrets with `insureco.db_secrets.SecretsManager`**, the one Secrets Manager client the repo has. It's renamed `insureco/secret_store.py`, because it will no longer serve only `db-init`. So `src/insureco/` goes in the zip, and `boto3` joins the `server` group, so the zip carries its own boto3 and doesn't depend on the runtime's (as AWS advises).
3. **Secrets become the environment variables the app already reads.** `backend/lambda_handler.py` sets `DATABASE_URL`, `AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY` in `os.environ` once per cold start, then imports the app. `agent_key.py` and `database.py` stay as they are. The function's only plain variables are `INSURECO_ENV=dev` and `PYTHONPATH`.
4. **Generated keys:** 40 characters, letters and digits only, so they need no escaping in `.env` or in a header.
5. **`env pull` reads the Function URL from a stack output, `AppUrl`**, through CloudFormation's `DescribeStacks`. That is an output, not an export, so ADR 0010 still holds. The trailing `/` is dropped. `.env` lines are set or removed in place, and other lines and comments are kept.
6. **`--env dev` on `seed`, `reset` and `set-password`** gives the engine the `insureco_app` secret's URL, with the bundle path fixed, through `engine_for(url)`. Nothing is written to `os.environ` or `.env`. `reset --env dev --confirm insureco` still has to name the database.
7. **Mangum runs with `lifespan="off"`**, since the app has no startup or shutdown hooks.

## Design

### `src/`

| Module | What it's for | Depends on |
|---|---|---|
| `insureco/names.py` (new) | Every deployed name, each written once: the stack name, the role URL secrets, the agent key secrets, the `AppUrl` output | — |
| `insureco/connect.py` | Gains `CA_BUNDLE` (moved from `db_init`) and `with_ca_bundle(url)` | `psycopg` |
| `insureco/secret_store.py` (renamed from `db_secrets.py`) | The `Secrets` protocol and the Secrets Manager implementation | `boto3` |
| `insureco/deployed.py` (new) | The `Deployed` protocol, which reads a stack output, and its CloudFormation implementation. The only other boto3 user | `boto3` |
| `insureco/env_file.py` (new) | Pure functions: set and remove keys in `.env` text, keeping every other line | — |
| `insureco/environments.py` (new) | `settings_for(env, secrets, deployed)`, the three settings `env pull` writes, named by `agent.settings`'s constants so each is written once, and the local key `env clear` restores. Never imported on Lambda | `names`, `connect`, `secret_store`, `deployed`, `agent.settings`, `backend.agent_key` |
| `insureco/cli.py` | Gains `env pull --env dev` and `env clear`, and `--env` on `reset` | `environments`, `env_file` |
| `backend/database.py` | `engine_for` uses `NullPool` when `deployed()` | `environment` |
| `backend/lambda_handler.py` (new) | Loads the secrets into the environment once, then `handler = Mangum(app, lifespan="off")` | `insureco.secret_store`, `insureco.names`, `insureco.connect`, `main` |
| `backend/cli.py` | `seed`, `set-password` and `reset` take `--env`, through `app_database_url`, which reads the `insureco_app` secret | `insureco.names`, `insureco.connect`, `insureco.secret_store` |

`backend` imports only `insureco`'s `connect`, `secret_store` and `names`, and never `agent`, since the Lambda's zip holds only `backend`, `insureco` and `evals`; a test imports the handler with the rest blocked. The commands in `insureco.cli` and `insureco.environments` import `backend` and `agent`, and the Lambda never loads them.

### `infra/`

| File | What it's for | Depends on |
|---|---|---|
| `app_bundle.py` (new) | `AppBundle`, CDK's `ILocalBundling`: checks that `npm` and `uv` exist and raises if either is missing, never falling back to Docker. It builds the dashboard, exports and installs the `server` wheels for `aarch64-manylinux_2_28`/3.12 with `--only-binary :all:`, then copies `src/backend`, `src/insureco`, `src/evals/{__init__,scoring}.py`, `context/plans.yaml`, `context/claims_manual.md`, `dashboard/dist` and `infra/certs/global-bundle.pem` | — |
| `app_stack.py` (new) | `insureco-<env>-app`: the log group (7 days), the two key secrets, the function, its Function URL, the reads granted on exactly three secrets, the `AppUrl` output | `app_bundle`, `insureco.names` |
| `app.py` | Builds the app stack beside the other two | `app_stack` |
| `data_stack.py` | Imports `secret_name` from `insureco.names` | `insureco.names` |

The asset's source path is `src/`, only because CDK needs one: the bundle reads the repo itself, and the asset is hashed by its output, since the pages and context files go in it too.

## Phases

After each phase a fresh subagent reviews the diff against `docs/CODING-STANDARDS.md` and the brief, as `docs/PROCESS.md` says. I fix what it would block the merge for, tick the boxes here, update `docs/STATUS.md` and commit.

### Phase 1: The app on Lambda

`insureco/names.py` (which also holds the database and role names, moved from `db_init` and the data stack), `with_ca_bundle`, the `secret_store.py` rename (not `secrets.py`, which would read as the standard library's), `NullPool` when deployed, and `backend/lambda_handler.py`.

- [x] pytest: with `AWS_LAMBDA_FUNCTION_NAME` set, `engine_for` on a Postgres URL uses `NullPool` and still connects through `connect`. Unset, it keeps the pool of 4.
- [x] pytest: `with_ca_bundle` replaces an existing `sslrootcert`, adds one when it's missing, keeps `sslmode=verify-full` and every other parameter, and the path it writes exists in the repo.
- [x] pytest: the handler, with a fake `Secrets`, reads the three secrets once over two invocations. It sets `DATABASE_URL` with the bundle path fixed, plus both keys. A Function URL event (payload v2) for `GET /api/health` returns 200 through Mangum, and `/docs`, `/redoc` and `/openapi.json` return 404.
- [x] pytest: the Origin check, deployed, accepts `Origin: https://<Host>` and refuses another origin (already covered by `test_guards.py` from 1b).
- [x] `make check` is green.

### Phase 2: The app's zip

`infra/app_bundle.py`, `boto3` added to the `server` group.

- [x] pytest: with `npm` or `uv` missing (`shutil.which` stubbed), `try_bundle` raises an error that names it. The copy step, run on a temporary directory with the build steps stubbed, gives exactly the layout above and no `metrics.py`, `tests/` or `.env`.
- [x] Once, by hand, not in `make check`: a real bundle into a temporary directory. I report its unzipped size against Lambda's 250 MB limit (216 MB; `check_size` now refuses over 240 MB), check that `pydantic_core`, `psycopg_binary` and `argon2` are the `aarch64` Linux builds, and check that `src/backend/main.py`, `dashboard/dist/index.html`, `context/plans.yaml` and `infra/certs/global-bundle.pem` are where `parents[2]` expects them.
- [x] `make check` is green.

### Phase 3: The stack

`infra/app_stack.py`, `app.py`, and the `Makefile`'s synth line with `-c bundle=skip`.

- [x] A template test asserts these settings on one `AWS::Lambda::Function`: `python3.12`, `arm64`, 1024 MB, timeout 60, `ReservedConcurrentExecutions` 10, no `VpcConfig`, handler `backend.lambda_handler.handler`, and environment `INSURECO_ENV=dev` and `PYTHONPATH` with nothing secret in it.
- [x] The same test asserts a log group with 7-day retention used by the function, an `AWS::Lambda::Url` with `AuthType: NONE`, two generated secrets with the key names (40 characters, no punctuation), and an `AppUrl` output with no `Export`.
- [x] The same test asserts that the function role's only Secrets Manager statements read exactly the two key secrets and `insureco-dev/database/insureco_app-*`, and nothing for `insureco_agent` or `insureco_memory`.
- [x] `cdk synth --strict` lists all three stacks, the data stack's template is unchanged apart from where `secret_name` is imported from, and `make check` is green.

### Phase 4: Reaching the deployed environment from the laptop

`insureco/deployed.py`, `env_file.py`, `environments.py`, `env pull`/`env clear`, and `--env` on `seed`, `reset` and `set-password`.

- [x] pytest, with a fake `Secrets` and a fake `Deployed`: `env pull --env dev` writes `CLAIMS_AGENT_API` (no trailing `/`), `CLAIMS_AGENT_API_KEY` (the direct key) and `AGENT_DATABASE_URL` (with the bundle path fixed). It replaces those keys if they are already there and leaves every other line and comment as it was. With no `.env`, it creates one.
- [x] pytest: `env clear` removes exactly those three keys and nothing else, and saying so is enough when they aren't there. (Phase 6 added one thing: it sets `CLAIMS_AGENT_API_KEY` back from `AGENT_DIRECT_KEY`, for the local app.)
- [x] pytest: a missing stack or an empty secret exits with a message naming it, and `.env` is not touched.
- [x] pytest: `seed --env dev` and `set-password --env dev` build their engine from the `insureco_app` secret (fake), not from `DATABASE_URL`, and `reset --env dev` still asks for `--confirm insureco`. `reset --agent --env dev` is refused, since `--agent` clears whatever `AGENT_DATABASE_URL` names. `CloudFormation.output` is tested against a stand-in boto3 client, and `.env` is written readable only by you.
- [x] `insureco env pull --help`, `insureco seed --help` and `make check` are green.

### Phase 5: Docs

`infra/README.md` (the app stack's deploy and teardown, the bundling it needs and the context that skips it), `docs/STATUS.md` (4b's commands and how to switch between local and deployed with `env pull`/`env clear`), and the `.env` settings in the briefs' README if they differ from what was built.

- [x] A reviewer subagent reads the docs against the code and finds no command or name that differs.
- [x] `make check` is green.

### Phase 6: Live check

Only with your go-ahead, and only the steps the brief lists. Every command uses `AWS_PROFILE=AIOps` in us-east-1.

- [x] `sts get-caller-identity` gives the `AIOps` account, and `GetAccountSettings` shows a concurrency limit of at least 110 (point 5 above).
- [x] I show you `cdk diff insureco-dev-app` (the real bundle), then deploy it.
- [x] `insureco seed --env dev`; `set-password` is yours to run, so the password never passes through me.
- [x] Sign in on the Function URL, and the queue page loads with the seeded claims. Done by you, since the password stays with you; you also saw CLM-1001's steps on its claim page.
- [x] `insureco env pull --env dev`, then the worker alone (`uv run --env-file .env insureco worker`), then `insureco work <the oldest waiting claim>`. The claim's Decision is complete on Aurora (read through `/api/claims/{id}`). The checkpoint and store tables have rows in schema `agent`, and their memory save is there. Its steps are recorded in the app (`app.steps`) and show on the deployed claim page.
- [x] `db-init` runs again so `insureco_memory` can read the store tables (point 6 above).
- [x] `insureco env clear` takes `.env` back to local mode.
- [x] I report the models' spend from the attempt's recorded cost, the Lambda's invocations and duration, and the stack's idle cost: two more secrets at about $0.80 a month, and a Lambda and Function URL that cost nothing while idle. That's against 4a's roughly $5.

Result, on the account behind the `AIOps` profile in us-east-1:
- **Concurrency:** the account's Lambda concurrency limit is 10, so it can reserve none. As you chose, the stack is deployed with `-c reservedConcurrency=off`, and the account's limit caps all its functions at 10 together.
- **Deploy:** `InsurecoDevApp` deployed in 63 s.
- **Seed:** `seed --env dev` filled 3 handlers and 101 claims in 24 s, including Aurora's resume. It printed "-1 inserted", a counting bug from brief 1a that only shows on Postgres. The fix counts the rows `RETURNING` gives back, and a reseed on Aurora then printed 0.
- **Function URL:** `/api/health` answered in 7.7 s cold. `/api` and `/agent` refuse without a session or key, and FastAPI's docs are off.
- **The worked claim:** the worker and `insureco work CLM-1001` started together, and both ran LangGraph's `setup()` on the empty schema, so the second failed on a migration key. A rerun approved CLM-1001 for $420.00, with the Payment `paid` and a complete Decision. The attempt has 21 steps: the security check, 5 tool calls, 14 lookups and the memory save. Checkpoint and store tables are filled in `agent`, with one memory under `customers.CUS-3001`.
- **`db-init`:** it said "Nothing changed". `insureco_memory` reads `agent.store` and is refused on `agent.checkpoints`.
- **`env clear`:** it removed the local `CLAIMS_AGENT_API_KEY` that `make dev` needs. It now sets it back from `AGENT_DIRECT_KEY`, and your `.env` was restored from a copy taken before the pull.
- **Spend:** the models cost $0.0019 (40,484 input and 646 output tokens). The Lambda made 54 calls in 3.5 s with no errors, inside the free tier. Aurora was awake for about 30–40 minutes, roughly $0.05–0.10.
- **Signing in:** you signed in on the Function URL and saw CLM-1001's steps on its claim page.

## Not in this slice

Cognito, the Gateway, the context and memory Lambdas, and the OpenAI key secret (brief 5). CloudFront, WAF, a custom domain.
