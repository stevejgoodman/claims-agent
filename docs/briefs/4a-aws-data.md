# Brief 4a: AWS data

Read first: [the briefs' README](README.md), [ADR 0009](../adr/0009-aurora-is-public-with-a-role-per-part.md), [ADR 0010](../adr/0010-phase-2-infrastructure-is-cdk-in-python.md), `docs/TECH-STACK.md`, and the aws-cdk skill.

## Where we're heading

All of Phase 2's data lives in one Aurora PostgreSQL cluster that scales to zero when nothing uses it: schema `app` for the app's tables, schema `agent` for the worker's checkpoints and memory, and a Postgres role for each part. This slice builds the CDK project and the two stacks that don't depend on the app, and `db-init`. It can be built alongside briefs 1a and 1b.

## Step 1: The CDK project

1. CDK in Python in `infra/`, in its own `infra` uv dependency group. L2 constructs where they cover our settings, L1 `Cfn*` for gaps.
2. Deployed from the laptop with the `AIOps` SSO profile in us-east-1. The stacks' `env` comes from `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION`. The account id is checked against local, uncommitted config and never committed. `cdk.context.json` is committed.
3. One environment, `dev`, from `-c env=dev`. Names are `insureco-<env>-…`. Tags `project=insureco` and `env=<env>` on everything.
4. No cross-stack exports: a later stack reads this one's secrets by name.
5. AWS's public RDS CA bundle, `global-bundle.pem`, is committed to `infra/certs/`.
6. `cdk synth --strict` runs in `make check` with no AWS credentials needed.

## Step 2: `insureco-account`

Deployed once per account:

1. **CloudWatch Transaction Search** (`AWS::XRay::TransactionSearchConfig`, one per account). Check first whether it's already on, and import it if so.
2. **An AWS Budget** of $20 a month filtered by `project=insureco`, emailing at 80% of actual spend and at 100% of forecast, to an address read from local config. Tell the user to activate `project` as a cost allocation tag in Billing.

## Step 3: `insureco-dev-data`

With termination protection on:

1. **Aurora PostgreSQL 17.9 or later**, Serverless v2 at 0–2 ACU, auto-pausing after 5 minutes, one writer in a single AZ, no replica, no RDS Proxy. Database `insureco`.
2. **Publicly accessible**, in the account's default VPC, with a security group open on 5432. A parameter group sets `rds.force_ssl=1`. This is an accepted risk (ADR 0009).
3. **Secrets:** the master secret, managed by RDS, and one empty secret for each role's URL (`insureco_app`, `insureco_agent`, `insureco_memory`), filled in by `db-init`.
4. **Removal:** `DESTROY`, with no final snapshot, since everything can be reseeded.

## Step 4: `insureco db-init`

Runs as master from `ADMIN_DATABASE_URL`, once, and is idempotent:

1. Creates the `vector` extension and the schemas `app` and `agent`.
2. Creates the roles: `insureco_app` owns `app`; `insureco_agent` owns `agent`; `insureco_memory` can only `SELECT` the store tables in `agent` (granted by default privileges, since the tables appear when the worker first runs `setup()`). Each role's `search_path` is set with `ALTER ROLE`, so URLs carry no `options=`.
3. Writes each role's URL, with `sslmode=verify-full` and the CA bundle's path, to its secret.
4. `--rotate` changes the roles' passwords and rewrites the secrets.
5. Every client connects with a 30 s connect timeout and one retry, to cover Aurora's resume.

Done when: tests run `db-init`'s SQL against a local Postgres if one is available and skip otherwise; the CDK stacks synth and a test asserts the cluster's settings from the template.

## Live check

With the user's go-ahead: `cdk bootstrap` if the account needs it, then deploy `insureco-account` and `insureco-dev-data`. Run `db-init` twice; the second run changes nothing. Each role connects with `verify-full` and can do only what it should: `insureco_app` creates a table in `app`, `insureco_memory` can't. Check the cluster pauses after 5 minutes with nothing connected. Report the stacks' resources and the expected idle cost.

## Not in this slice

The app stack (brief 4b), Cognito and the Gateway (brief 5). A private VPC, an IP allow-list, Alembic.

## Undercover reference

Undercover used Supabase and a lab notebook, so there's no direct model. Follow ADR 0010 and the aws-cdk skill.

Background: [Can Aurora scale to zero and still serve the app, the agent and memory?](https://github.com/stevejgoodman/claims-agent/issues/23), [Where does Phase 2's data live, and how does each part reach it?](https://github.com/stevejgoodman/claims-agent/issues/25), [Which infra-as-code tool builds Phase 2, and which environments does it make?](https://github.com/stevejgoodman/claims-agent/issues/26).
