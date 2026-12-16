---
type: operational guide
title: Local Development, Deployment, and Environment Switching
description: Safe procedures for running InsureCo locally, operating the deployed dev stack, initializing Aurora, and switching the worker between direct and Gateway routes. Covers destructive resets, secret handling, CDK resource changes, validation, and the known deployed load-test gap.
tags: [local development, deployment, environments, operations, AWS, SQLite, Aurora]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-fb45529fa7308c451b36f591
    resource: repo://docs/STATUS.md
  - id: openwiki-source-862443b88cee5adeb9e4ba55
    resource: repo://infra/README.md
  - id: openwiki-source-012f2c78e3b1446dfc35803f
    resource: repo://Makefile
  - id: openwiki-source-8c3c441c14c5017d94a52356
    resource: repo://src/agent/persistence.py
  - id: openwiki-source-bcde7e720b8f0cd226adccfb
    resource: repo://src/agent/settings.py
  - id: openwiki-source-80317fee2a88d1b5edb7a21b
    resource: repo://src/backend/cli.py
  - id: openwiki-source-3f3b6c7c2ae6ca83151c4201
    resource: repo://src/backend/seed.py
  - id: openwiki-source-f1527e6e8c302c234151684b
    resource: repo://src/insureco/cli.py
  - id: openwiki-source-696804d76a4b27012f6d5629
    resource: repo://src/insureco/db_init.py
  - id: openwiki-source-9da34adbead4ed3c7e6dfb05
    resource: repo://src/insureco/env_file.py
  - id: openwiki-source-fdd33b2df184bb7ca3594f09
    resource: repo://src/insureco/environments.py
  - id: openwiki-source-cb5b6b39812898c7e0ec166f
    resource: repo://src/memory_store/store.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Local Development, Deployment, and Environment Switching

This page is the operational boundary between an all-local checkout and the deployed `dev` environment. It complements [State and persistence](../architecture/state-and-persistence.md), [Gateway and AWS](../integrations/gateway-and-aws.md), [Quickstart](../quickstart.md), and [Validation](../testing/validation.md).

## Safety rules

- **Ask before deploying, destroying, or otherwise creating, changing, or deleting AWS resources.** CDK `diff` is an inspection step; `deploy`, `destroy`, `cdk bootstrap`, termination-protection changes, and secret writes change resources or cost.
- Never paste, print, commit, or place secret values in documentation or source control. In particular, do not put `ADMIN_DATABASE_URL` in `.env` or a file. Do not expose `.env`, `.env.omni`, `infra/local.json`, database URLs, agent keys, Cognito client secrets, or the OpenAI key.
- Use the intended reset explicitly. `insureco reset --confirm` is for **application data**; `insureco reset --agent` is for **agent checkpoints and memory**. They are separate and cannot be combined.
- Commands below assume the repository root unless a `cd` is shown.

## Which environment is running?

| Concern | Local | Deployed `dev` |
|---|---|---|
| App and handler pages | `uvicorn` on `http://localhost:8000`; Vite on `5173` | Lambda behind the stack's public Function URL |
| App database | SQLite under `.local/` unless `DATABASE_URL` is set | Aurora PostgreSQL, app role `insureco_app` |
| Worker | Laptop, direct route by default | Laptop against the deployed app; Gateway route when `GATEWAY_URL` is set |
| Checkpoints and memory | SQLite files in `.local/` | Aurora `agent` schema as `insureco_agent`; memory is read by the Gateway memory Lambda on the Gateway route |
| Gateway and Cognito | Not used | `insureco-dev-gateway` and Cognito client credentials |

The worker chooses the Gateway route when `GATEWAY_URL` is non-empty and the direct app route otherwise. A run records the route it used. The deployed phase is complete through Phase 2 brief 6, but check 2 was only partial: the requested load of 25 claim agents was not applied (the dispatch ran at 2). No check throttled the system, so behavior under the assumed app 429/5xx and target-throttling messages remains a status gap, not a guarantee.

```mermaid
flowchart TD
    Start["Start worker or insureco work"] --> GatewayCheck{"GATEWAY_URL set?"}
    GatewayCheck -->|yes| Token["Get Cognito token and list Gateway tools"]
    Token --> GatewayRoute["Call app, context and memory through Gateway"]
    GatewayCheck -->|no| DirectRoute["Call local or deployed app directly"]
    GatewayRoute --> Attempt["Run claim attempt and persist checkpoint and memory"]
    DirectRoute --> Attempt
```

*This flow shows how `GATEWAY_URL` selects the worker's runtime route.*

## One-time local setup

Install locked Python and JavaScript dependencies, then install the repository hook:

```sh
uv sync
cd dashboard && npm ci
cd ../infra && npm ci
cd ..
uv run insureco --help
make hooks
```

`infra/local.json` is git-ignored and contains the account, budget email, VPC, availability zones, and subnet IDs used by CDK. Copy `infra/local.example.json` to it and fill it only when working with a real account. CDK checks that the configured account matches the current credentials; without `CDK_DEFAULT_ACCOUNT`, CI and `make check` use example placeholders.

## Local development

### Seed and credentials

Local `seed` creates the application tables and inserts absent seed rows. It uses SQLite in `.local/` unless `DATABASE_URL` is explicitly set:

```sh
uv run insureco seed
uv run insureco set-password HND-01
```

The password command prompts twice on a terminal or reads one line from stdin. For disposable local seeding only, `HANDLER_SEED_PASSWORD` can seed handler passwords when it is at least 12 characters; while set, each seed reapplies it. Do not use that shortcut for shared or deployed credentials.

There are no application migrations. After a schema change, reset and reseed the intended application database rather than assuming an old database can be upgraded:

```sh
uv run insureco reset --confirm local
uv run insureco seed
```

`--confirm` must name the actual database. It drops application tables only and refuses a mismatched name. It never clears the worker's checkpoints or memory.

### Start the local stack

`make dev` starts all three local processes and stops them together: the app with reload on port 8000, the dashboard Vite server on port 5173, and the worker. It loads `.env` and, if present, `.env.omni`; it sets `APP_ORIGINS` to the Vite and app origins and disables the AWS LangChain instrumentor for the worker. Put only local settings in `.env`, including the local direct agent key, `OPENROUTER_API_KEY`, and (for embeddings) `OPENAI_API_KEY`.

Run:

```sh
insureco env clear
make dev
```

`env clear` is important after working against `dev`: it removes pulled API, Aurora, Gateway, and Cognito settings, then restores `CLAIMS_AGENT_API_KEY` from the local `AGENT_DIRECT_KEY` when available. The worker's local persistence is selected by the absence of `AGENT_DATABASE_URL`; it uses `.local/checkpoints.db` and `.local/memory.db` with `sqlite-vec`.

For the normal repository gate, run:

```sh
make check
```

This runs Python lint, formatting, type checking, pytest with coverage, dashboard lint/format/typecheck/tests, and strict CDK synthesis with `bundle=skip`. It does not read `.env` and is intended to make no network calls beyond dependency installation. Never deploy an artifact synthesized with `bundle=skip`; that mode intentionally builds no function zip.

## Aurora initialization and deployed operation

### Ask before infrastructure changes

The deployed stacks are `insureco-account` (Transaction Search and budget), `insureco-dev-data` (Aurora and role secrets), and `insureco-dev-app` (Lambda app, Gateway, Cognito, targets, logs, and generated agent keys). Deployment is performed from the laptop with the `AIOps` SSO profile in `us-east-1`:

```sh
aws sso login --profile AIOps
export AWS_PROFILE=AIOps AWS_REGION=us-east-1
```

Before running any command that creates or changes resources, confirm the intended account, region, stack, and cost impact with the operator. For an approved deployment, inspect first:

```sh
cd infra
npx cdk diff InsurecoAccount InsurecoDevData -c env=dev
npx cdk diff InsurecoDevApp -c env=dev
```

The data stack must exist and `db-init` must have run before the app receives its first request. The app account currently needs the no-reservation setting because its Lambda account limit is 10; if approved for this environment, use `-c reservedConcurrency=off` consistently for app deployment:

```sh
npx cdk deploy InsurecoDevApp -c env=dev -c reservedConcurrency=off
```

Do not run that command, `cdk bootstrap`, `cdk destroy`, termination-protection changes, or any direct AWS secret command without approval. The OpenAI secret is deliberately empty after creation/recreation and must be populated by an approved operator without putting the value in a file or command history; use a protected shell input rather than documenting the value.

### Initialize roles and schemas

`db-init` runs as the Aurora master from `ADMIN_DATABASE_URL`, creates the `vector` extension, `app` and `agent` schemas, and the `insureco_app`, `insureco_agent`, and read-only `insureco_memory` roles. It writes each role URL to Secrets Manager only after the SQL transaction commits. A repeat is idempotent and preserves existing passwords; `--rotate` deliberately changes all role passwords and rewrites their secrets.

Construct the master URL in the shell from the RDS endpoint, percent-encode the password, and unset it immediately afterward. The CA bundle must be the checkout's `infra/certs/global-bundle.pem`:

```sh
export ADMIN_DATABASE_URL="postgresql://postgres:<password>@<cluster endpoint>:5432/insureco?sslmode=verify-full&sslrootcert=$PWD/infra/certs/global-bundle.pem"
uv run --no-env-file insureco db-init
unset ADMIN_DATABASE_URL
```

The first worker start creates checkpoint and memory store tables in the `agent` schema. Run `db-init` again afterward so `insureco_memory` receives `SELECT` only on `agent.store` and `agent.store_vectors`; otherwise the memory Lambda finds no readable store tables. Role URLs contain a machine-local absolute CA-bundle path and are rewritten for the process that reads them.

### Seed and run the deployed stack

After approved infrastructure and database initialization:

```sh
uv run insureco seed --env dev
uv run insureco set-password HND-01 --env dev
uv run insureco env pull --env dev
uv run --env-file .env insureco worker
```

`--env dev` reads the app role URL from its Secrets Manager entry rather than placing `DATABASE_URL` in `.env`. `env pull` reads CloudFormation outputs for the app URL, direct agent key, Gateway URL, Cognito client ID and token URL, and reads the Cognito client secret from Cognito because it is not a stack output. It writes the agent role URL with the local CA-bundle path and makes `.env` mode `0600` because it now contains credentials.

With pulled settings, the worker validates the Gateway route at startup by obtaining a Cognito token and listing the Gateway's tools; it exits if either fails. To test the deployed app without the Gateway, clear the Gateway variable for that process:

```sh
GATEWAY_URL= uv run --env-file .env insureco worker
```

The worker and `insureco work CLM-xxxx` can both initialize an empty Aurora agent schema; setup is serialized with a PostgreSQL advisory lock. Each persistence mode uses the `agent` role for checkpoints and memory. The Gateway memory target uses the read-only role and does not refresh memory TTLs.

## Switching safely

Treat switching as a whole-file configuration transition, not as manual copying of individual secrets:

```sh
# deployed dev; requires approved AWS credentials and an existing deployment
uv run insureco env pull --env dev
uv run --env-file .env insureco worker

# return to local SQLite/direct mode
uv run insureco env clear
make dev
```

`env pull` fails if the app stack is absent, an expected output is missing, or a required secret is empty. It preserves unrelated `.env` lines while replacing the pulled keys. Never commit the resulting file. `env clear` removes exactly the pulled keys and restores the local direct key; it does not delete or reset deployed data.

## Reset and recovery reference

| Command | Scope | Important consequence |
|---|---|---|
| `uv run insureco reset --confirm local` | Local app database | Drops local application tables; reseed afterward |
| `uv run insureco reset --confirm insureco --env dev` | Deployed app database | Drops Aurora `app` tables only; approval and reseeding required |
| `uv run --env-file .env insureco reset --agent` | Agent persistence selected by `AGENT_DATABASE_URL` | Clears checkpoint and memory tables/files; does not touch app tables |
| `uv run insureco db-init --rotate` | Aurora roles and their Secrets Manager URLs | Rotates all role passwords; retry if secret publication fails |

Never use `reset --agent --env dev`: the CLI rejects that combination. To clear deployed agent state, pull the environment, ensure `.env` points at the intended Aurora agent URL, and run `reset --agent`. To reset app data, use `--confirm` with the database name; the confirmation is intentionally explicit.

## Deployment artifacts and teardown warnings

CDK builds the three Lambda zips locally with `npm` and `uv`, targeting arm64 Python 3.12 and the locked `aarch64-manylinux_2_28` wheels. A normal synth/diff/deploy therefore needs those tools and can perform local builds. The app bundle includes the built dashboard, backend, shared modules, plans/manual, and CA bundle; bundling refuses an unzipped app over 240 MB.

The app stack has no termination protection; the data stack does. Destroying the app creates new agent keys and a new Cognito client, and empties the OpenAI secret. Destroying data requires first disabling termination protection and permanently removes the database. Both are destructive resource changes requiring explicit approval and a recovery plan; do not treat the teardown commands as routine cleanup.

## Operational status

The deployed Phase 2 checks establish the current status described above, not a blanket production guarantee. In particular, the 25-agent load was not actually exercised and throttling was not observed. Consult the plans and [Validation](../testing/validation.md) before claiming load, retry, or 5xx behavior has been live-verified. The next planned phase moves the agent to AgentCore Runtime.
