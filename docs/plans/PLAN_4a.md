# Plan: Brief 4a, AWS data

Branch: `phase2-4a-aws-data`, from `main`. Nothing in the build creates, changes or deletes AWS resources until phase 6, and I ask before that and before any `git push`. Tests never use AWS, a network or `.env`.

## Context

Phase 2's data is one Aurora PostgreSQL cluster (ADR 0009) built with CDK in Python (ADR 0010). This slice builds `infra/`, the two stacks that don't depend on the app, `insureco-account` and `insureco-dev-data`, and `insureco db-init`. It also gives the clients that already exist (the app's engine, the worker's pool) the connect timeout and retry the brief asks of "every client". Brief 4b builds the app stack on top.

## Things I found that you should know first

1. **The AWS tools in this session are signed in to a different account.** `GetCallerIdentity` returns another account as root, not the `AIOps` profile's account in memory. I changed nothing, and everything below about that account is unverified for the target one: in another account Transaction Search is already ACTIVE, there is no `CDKToolkit` stack, no cluster, and a default VPC. Phase 6 begins by checking `AWS_PROFILE=AIOps aws sts get-caller-identity` gives the `AIOps` account.
2. **Docker isn't running** here, and there is no local Postgres. The `db-init` SQL tests skip without one, as the brief allows, but I want them to run at least once for real, so phase 4 starts Docker Desktop and uses a `pgvector/pgvector:pg17` container.
3. **Aurora PostgreSQL 17.9 exists** in us-east-1 (17.10 and 17.11 too). I pin 17.9, the floor the brief names, so the cluster is never newer than what's been checked.

## Choices the brief leaves open or conflicts on

Each has a recommendation, which this plan uses. 1 and 2 deviate from the brief, so I need your say-so.

1. **The default VPC's ids come from local config, not a CDK lookup.** `Vpc.from_lookup` writes the account id into `cdk.context.json`, and the brief wants that file committed and the account id never committed. So `infra/local.json` (git-ignored) holds `account`, `budget_email`, `vpc_id`, `availability_zones` and `subnet_ids`, and the stack uses `Vpc.from_vpc_attributes`. `infra/local.example.json` is committed. With no `CDK_DEFAULT_ACCOUNT`, which is `make check` and CI, synth uses the example's placeholders. With one set, `local.json` must exist and its `account` must match, or the app refuses to synth. `cdk.context.json` stays committed, nearly empty.
2. **`insureco_memory` gets `SELECT` on the store tables by name, not through default privileges.** Default privileges can't pick tables: they'd also let the memory role read the worker's checkpoint tables, which hold claim text, and ADR 0009 promises only the store tables. So `db-init` grants `SELECT` on `agent.store` and `agent.store_vectors` whenever they exist, and prints a note when they don't yet. The cost is one more `db-init` run after the worker first runs `setup()`. The run is idempotent, and forgetting it fails loudly with "permission denied". If you'd rather keep the brief's default privileges, say so; it's one line of SQL.
3. **`vector` goes in schema `public`, and the roles' `search_path` is `agent, public`** (`app` alone for `insureco_app`). Created in `agent`, a `vector(1536)` column in the store would not resolve for a role that can't see the extension's schema. The brief says only that `search_path` is set with `ALTER ROLE`.
4. **The CA bundle path in each URL secret is an absolute path on the machine that ran `db-init`.** That's right for the laptop, where `env pull` will copy the URLs. The app Lambda has a different path to the bundle, and libpq lets the URL's `sslrootcert` win over `PGSSLROOTCERT`, so brief 4b will have to rewrite it when it bundles `infra/certs/`. I'm flagging it for 4b and not solving it here.
5. **Role secrets are L1 `CfnSecret` with no generated value.** The L2 `Secret` generates a password when it's given nothing, and the brief wants them empty. `db-init` fills them. Their names are `insureco-<env>/database/<role>`, so 4b reads them by name.
6. **The master secret is RDS-managed** (`ManageMasterUserPassword`), through the L2's option if the installed `aws-cdk-lib` has one, else an L1 override. RDS rotates it every 7 days, which is harmless since `db-init` takes the master URL fresh each run.
7. **`cdk` is pinned in `infra/package.json`** and run with `npx cdk`, with a committed lockfile, as the skill advises, so CI gets the same CLI. `make check` runs `cd infra && npm ci && npx cdk synth --strict -c env=dev`.
8. **Destroying `insureco-dev-data` needs two steps**: turn termination protection off, then `cdk destroy`. Secrets Manager keeps a deleted secret's name for 30 days, so a destroy followed by a redeploy needs `delete-secret --force-delete-without-recovery` on the role secrets first. I'll put both in `infra/README.md`.

## Design

### `infra/`, one job per file

| File | What it's for | Depends on |
|---|---|---|
| `cdk.json` | `app` runs `uv run --no-env-file python app.py`; feature flags | — |
| `package.json`, `package-lock.json` | The pinned `aws-cdk` CLI | — |
| `local.example.json` | The shape of the git-ignored `local.json` | — |
| `local_config.py` | Reads `local.json`, or the example when no account is set; `Config` is a frozen dataclass; checks the account | — |
| `app.py` | Makes the `App`, reads `-c env=…`, tags everything, builds the two stacks with `env` from `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION` | the others |
| `account_stack.py` | `insureco-account`: Transaction Search, the budget | `local_config` |
| `data_stack.py` | `insureco-<env>-data`: cluster, writer, parameter group, security group, subnet group, four secrets | `local_config` |
| `certs/global-bundle.pem` | AWS's RDS CA bundle, from the URL in AWS's documentation | — |
| `README.md` | Deploy, import, teardown, `db-init` run order | — |

Names (`insureco-<env>-…`), the tags and the secret names are each written once, in `app.py` and `data_stack.py`, and passed or imported from there. Stacks are `InsurecoAccount` and `InsurecoDevData` as construct ids; the CloudFormation names are the `insureco-…` ones. No exports: nothing in the data stack is read by another stack except by secret name.

### `db-init`, in `src/insureco/`

| Module | What it's for | Depends on |
|---|---|---|
| `connect.py` | The one way to open a Postgres connection: `CONNECT_TIMEOUT = 30`, `connect(url)` with one retry on `OperationalError` | `psycopg` |
| `db_init.py` | The SQL and the reconcile: extension, schemas, roles, grants, `search_path`, `--rotate`; builds each role's URL | `connect`, `db_secrets` |
| `db_secrets.py` | A `Secrets` protocol with `read(name)` and `write(name, value)`, and the Secrets Manager implementation, with `boto3` imported only here | `boto3` |
| `cli.py` | `db-init [--rotate]`, one subparser calling `run_db_init` | `db_init` |

`boto3` and `aws-cdk-lib` go in a new `infra` dependency group, which I add to `default-groups`, so `uv sync` and CI get them. `ruff`, `ty` and `pytest` learn about `infra/` (`include`, `src`, `pythonpath`).

How `db-init` behaves:
- It reads `ADMIN_DATABASE_URL` from the environment, never from a file, and connects as master with `connect`.
- Each role's password comes from its secret if the secret has one, else it's generated. A role that exists with a filled secret is left alone, so the second run changes nothing: no `ALTER ROLE ... PASSWORD`, no new secret version. A role with an empty secret gets a password and the secret gets its URL. `--rotate` generates new passwords for all three and rewrites the secrets.
- Each URL is `postgresql://<role>:<password>@<host>:5432/insureco?sslmode=verify-full&sslrootcert=<absolute path>`, with the host taken from the admin URL. No `options=`.
- Everything is `IF NOT EXISTS` or `DO` blocks that look first, in one transaction; revokes and grants are idempotent by nature.
- Grants: `insureco_app` owns `app`, `insureco_agent` owns `agent`, nothing from `PUBLIC` on either schema, and `insureco_memory` has `USAGE` on `agent` and `public` plus `SELECT` on the store tables (choice 2).

### Clients' timeout and retry

`connect_timeout=30` and one retry go to every Postgres client that exists after this slice:
- the app's SQLAlchemy engine in `backend/database.py`, through a `do_connect` listener that calls `connect`;
- the worker's pool in `agent/persistence.py`, which already retries in the background, so it only gains `connect_timeout` in its `kwargs`;
- `db-init`.

`insureco.connect` is a new import for `backend` and `agent`. The app's zip in brief 4b must include it; I'll note that in `infra/README.md`. The memory Lambda in brief 5 will use it too.

## Phases

After each phase a fresh subagent reviews the diff against `docs/CODING-STANDARDS.md` and the brief, as `docs/PROCESS.md` says, and I fix what it would block the merge for, tick the boxes here, update `docs/STATUS.md` and commit.

### Phase 1: The CDK project

`infra/` skeleton, `local_config`, `app.py` with tags and the account check, `cdk.json`, the pinned CLI, the CA bundle, the `infra` group, tool config for `ruff`, `ty` and `pytest`, `.gitignore` (`infra/local.json`, `cdk.out`, `infra/node_modules`), the `Makefile` and `check.yml` changes.

- [x] pytest: `local_config` reads a given file; with no account set it falls back to the example's placeholders; with `CDK_DEFAULT_ACCOUNT` set and no `local.json`, or a different account in it, it raises with a message that names neither id in full.
- [x] `global-bundle.pem` is in `infra/certs/` and `openssl crl2pkcs7 -nocrl -certfile … | openssl pkcs7 -print_certs` lists the Amazon RDS roots for us-east-1.
- [x] `make check` is green. `cdk synth --strict` joins it in phase 2, since an app with no stacks fails synth; it runs with `env -i`, `PATH`, `HOME` and `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` set to `/dev/null`, because the CLI otherwise finds `~/.aws`.
- [x] `git grep` for the `AIOps` account id finds nothing outside git-ignored files.

### Phase 2: `insureco-account`

- [x] A synth test asserts: one `AWS::XRay::TransactionSearchConfig`; one `AWS::Budgets::Budget` of type `COST`, `MONTHLY`, limit 20 `USD`, tag filter on `project` = `insureco`, an `ACTUAL` notification at 80 % and a `FORECASTED` one at 100 %, both emailing the configured address; the tags; no termination protection.
- [x] Before writing the Transaction Search resource I read its CloudFormation documentation for whether it needs a CloudWatch Logs resource policy for X-Ray, and the stack includes one if it does.
- [x] `make check` is green.

### Phase 3: `insureco-dev-data`

First I read the installed `aws-cdk-lib`'s `DatabaseCluster` for scale to zero, `serverless_v2_auto_pause_duration`, managed master passwords and public access, and use the L2 wherever it covers a setting.

- [x] A template test asserts: engine `aurora-postgresql` 17.9; `ServerlessV2ScalingConfiguration` with `MinCapacity` 0, `MaxCapacity` 2 and `SecondsUntilAutoPause` 300; exactly one `AWS::RDS::DBInstance`, `db.serverless`, `PubliclyAccessible: true`; no `DBProxy`; database name `insureco`; `ManageMasterUserPassword: true`; a cluster parameter group with `rds.force_ssl` = `1`; a security group ingress on 5432 from `0.0.0.0/0`; in the default VPC's subnets from config; `DeletionPolicy: Delete` on the cluster and instance and no snapshot; three `AWS::SecretsManager::Secret`s named `insureco-dev/database/insureco_app`, `…_agent` and `…_memory`, each with no `GenerateSecretString` or `SecretString`; the stack's termination protection is on; no `Export` in the template.
- [x] `cdk synth --strict -c env=dev` shows both stacks and `make check` is green.

### Phase 4: `insureco db-init`

- [x] pytest, with an in-memory `Secrets` fake and a recorded SQL log, no database: the statements it issues for an empty database, and, when everything exists and the secrets are filled, none that create a role, set a password or write a secret (the grants, owners and `search_path` are re-issued, being idempotent, and the Postgres test shows the catalogs unchanged); `--rotate` alters all three passwords and rewrites all three secrets; a URL has `sslmode=verify-full`, the bundle's absolute path, no `options=`, and the admin URL's host; a missing `ADMIN_DATABASE_URL` exits with a message and does nothing.
- [x] pytest against a real Postgres from `TEST_POSTGRES_URL`, skipped when it isn't set: run `db-init` twice and compare catalogs and the fake's secret versions, so the second run changes nothing; connecting as each role, `insureco_app` creates a table in `app` and can't in `agent`; `insureco_agent` creates a table in `agent`, creates a `vector(1536)` column, and can't touch `app`; `insureco_memory` can `SELECT` from `agent.store` once it exists and can't create, insert or read a checkpoint table; each role's `SHOW search_path`.
- [x] That Postgres test passes against a `pgvector/pgvector:pg17` container, which I start and stop myself, and I say in my report that it is the only run, since `make check` skips it.
- [x] `insureco db-init --help` shows `--rotate`, and `make check` is green.

### Phase 5: Connect timeout and retry

- [x] pytest: `connect` passes a 30 s timeout, retries once after an `OperationalError` and then raises the second error, and doesn't retry other errors; the app's engine routes Postgres connects through it (checked with a stand-in driver, since SQLite needs no timeout); the worker's pool kwargs include `connect_timeout`.
- [x] The SQLite path of the app and the worker is unchanged, and the existing suite passes.
- [x] `make check` is green.

### Phase 6: Live check

Only with your go-ahead, and only the steps the brief lists. Every command is `AWS_PROFILE=AIOps`, us-east-1.

- [x] `sts get-caller-identity` returns the `AIOps` account's id. I create `infra/local.json` from you: the budget email and the default VPC's ids, which I read with `describe-vpcs` and `describe-subnets`, shown to you first.
- [x] `cdk bootstrap` if `CDKToolkit` is missing. I show `cdk diff` for both stacks before each deploy.
- [x] Transaction Search: if it's already on in the account, `cdk import` it into `insureco-account`, else deploy it. Then deploy `insureco-account` and `insureco-dev-data`.
- [x] I tell you to activate `project` as a cost allocation tag in Billing, which I can't do.
- [x] `db-init` runs twice, with `ADMIN_DATABASE_URL` built in the shell from the master secret and the cluster endpoint, never written to a file. The second run's output says nothing changed and the three secrets keep their version ids.
- [x] Each role connects with `verify-full`: `insureco_app` creates and drops a table in `app`; `insureco_memory` fails to create one; `insureco_agent` can't read `app`.
- [x] With nothing connected, `ServerlessDatabaseCapacity` reaches 0 about 5 minutes later, checked in CloudWatch, and the first connection afterwards resumes it, with the time it took.
- [x] I report each stack's resources and the expected idle cost against ADR 0010's about $7 a month, with the live check's own spend.

Result: the stacks deployed with the `AIOps` profile in us-east-1. Transaction Search was already on, so `insureco-account` was deployed with `-c transactionSearch=skip` and the existing config then imported (no drift); the resource has `DeletionPolicy: Retain`. `db-init` ran twice: the second said "Nothing changed." and the three secrets kept one version each. The `GRANT <role> TO CURRENT_USER WITH SET TRUE` works on Aurora. Over `verify-full` each role did what it should and nothing else. Capacity fell from 2 to 0 about 8 minutes after the last connection, and the first connection after that took 14.3 s (the next 0.8 s). Idle cost is estimated at about $5 a month: Secrets Manager $1.60 for four secrets, the public IPv4 address about $3.65, storage pennies, compute $0 while paused; the live check's compute was well under $0.20.

## Not in this slice

The app stack (brief 4b), Cognito and the Gateway (brief 5), a private VPC, an IP allow-list, Alembic, `insureco env pull` and the memory Lambda's use of `connect`.
