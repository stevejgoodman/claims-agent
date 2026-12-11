# InsureCo's AWS infrastructure

CDK in Python, deployed from the laptop with the `AIOps` SSO profile in us-east-1. Three stacks:

- `insureco-account`: Transaction Search and the $20 monthly budget. Once per account.
- `insureco-<env>-data`: the Aurora cluster and the three role secrets. Termination protection is on.
- `insureco-<env>-app`: the app on Lambda behind a public Function URL (ADR 0008), its log group, and the two generated agent keys. Of the secrets, its role reads only those keys and the `insureco_app` URL secret.

## Set up

1. `aws sso login --profile AIOps`, then `export AWS_PROFILE=AIOps AWS_REGION=us-east-1`.
2. `cp local.example.json local.json` and fill it in: your account id, the budget email, and the default VPC's id, availability zones and subnet ids. `local.json` is git-ignored. `cdk` refuses to run if its account differs from the credentials'.
3. `cd infra && npm ci`.

Every command takes `-c env=dev`, and `npx cdk` is the pinned CLI. The CLI names stacks by their construct ids: `InsurecoAccount`, `InsurecoDevData` and `InsurecoDevApp`.

## Deploy

```
npx cdk bootstrap            # once per account, if CDKToolkit is missing
npx cdk diff InsurecoAccount InsurecoDevData -c env=dev
npx cdk deploy InsurecoAccount InsurecoDevData -c env=dev
```

```
npx cdk diff InsurecoDevApp -c env=dev
npx cdk deploy InsurecoDevApp -c env=dev
```

Lambda keeps a minimum of each account's concurrency unreserved, so an account whose limit is only 10 (the one behind the `AIOps` profile, for now) can reserve none. There, `diff` and `deploy` take `-c reservedConcurrency=off` (only `off` is recognised), and the account's own limit caps all its functions together, the app included, at 10 at once:

```
npx cdk deploy InsurecoDevApp -c env=dev -c reservedConcurrency=off
```

The app stack needs the data stack deployed and `db-init` run first, since the app reads the `insureco_app` secret on its first request.

If Transaction Search is already on in the account, `cdk import` it into `insureco-account` first. Then activate `project` as a cost allocation tag in Billing, or the budget's tag filter sees nothing.

## Fill the database

`db-init` runs as the master user, whose password RDS manages in Secrets Manager. Build the URL in your shell and never write it to a file:

```
export ADMIN_DATABASE_URL="postgresql://postgres:<password>@<cluster endpoint>:5432/insureco?sslmode=verify-full&sslrootcert=$PWD/certs/global-bundle.pem"
uv run --no-env-file insureco db-init
```

Run it again after the worker first starts, so `insureco_memory` can read the store tables. `--rotate` gives every role a new password.

Each role's URL holds the absolute path of `certs/global-bundle.pem` on the machine that ran `db-init`. Whoever reads a URL (the Lambda, `insureco env pull`, `--env dev`) points it at the bundle beside its own code with `insureco.connect.with_ca_bundle`.

## The app's zip

`cdk synth`, `diff` and `deploy` build the app's zip on this machine, with no Docker, so they need `npm` and `uv` on the PATH and refuse to run without them:

1. `npm ci && npm run build` in `dashboard/`.
2. The `server` dependency group's locked wheels, for `aarch64-manylinux_2_28` and Python 3.12 (Lambda's python3.12 runs on Amazon Linux 2023). `manylinux2014` won't do: `argon2-cffi-bindings` has no arm64 wheel for it.
3. `src/backend`, `src/insureco`, `src/evals/__init__.py` and `src/evals/scoring.py`, the plans and the claims manual from `context/`, `dashboard/dist` and `infra/certs/global-bundle.pem`, in the repo's layout. The function sets `PYTHONPATH=/var/task/src:/var/runtime`, so the app finds its files where it does locally.

It comes to about 216 MB unzipped; bundling refuses anything over 240 MB, since Lambda unzips at most 250 MB.

`make check` synths with `-c bundle=skip`, which builds no zip and so needs no network. Never deploy with it: the function would have no wheels.

## Working against the deployed app from the laptop

```
uv run insureco seed --env dev            # the deployed database, as insureco_app
uv run insureco set-password HND-01 --env dev
uv run insureco env pull --env dev        # CLAIMS_AGENT_API, CLAIMS_AGENT_API_KEY, AGENT_DATABASE_URL into .env
uv run --env-file .env insureco worker
uv run insureco env clear                 # back to all-local
```

`--env dev` reads the `insureco_app` secret, so `DATABASE_URL` never sits in `.env`. `reset` takes the database's name: `insureco reset --confirm insureco --env dev`.

## Tear down

The app stack has no protection: `npx cdk destroy InsurecoDevApp -c env=dev`. Destroying and redeploying it generates new agent keys: run `insureco env pull --env dev` again after it.

The data stack: turn termination protection off, then destroy:

```
aws cloudformation update-termination-protection --no-enable-termination-protection --stack-name insureco-dev-data
npx cdk destroy InsurecoDevData -c env=dev
```

If a redeploy says a secret's name is still taken (Secrets Manager can keep a deleted secret's name for up to 30 days), run `aws secretsmanager delete-secret --force-delete-without-recovery --secret-id insureco-dev/database/<role>` for each role.
