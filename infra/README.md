# InsureCo's AWS infrastructure

CDK in Python, deployed from the laptop with the `AIOps` SSO profile in us-east-1. Three stacks:

- `insureco-account`: Transaction Search and the $20 monthly budget. Once per account.
- `insureco-<env>-data`: the Aurora cluster and the three role secrets. Termination protection is on.
- `insureco-<env>-app`: the app on Lambda behind a public Function URL (ADR 0008), its log group, and the two generated agent keys. Of the secrets, its role reads only those keys and the `insureco_app` URL secret. Since brief 5 it also holds the Gateway route's pieces:
  - the agent's Cognito user pool (Essentials plan), its one client-credentials client and the V3_0 pre-token trigger (`pre_token.py`), which copies `claim_id` and `customer_id` into each token;
  - the app, context and memory Lambda targets, and the `insureco-<env>/openai-key` secret the memory Lambda reads, which the stack makes empty. The app target's function sends each call on to the Function URL with the gateway agent key, the one secret it reads (ADR 0011);
  - the Gateway `insureco-<env>-gateway`: Cognito tokens in, the `app`, `context` and `memory` Lambda targets out, with a role that invokes the three functions and reads no secret, DEBUG errors, and a Policy engine in LOG_ONLY with one placeholder policy. Its logs go to `/aws/vendedlogs/bedrock-agentcore/gateway/insureco-<env>-gateway`, kept 7 days, and its traces to X-Ray.

  The stack outputs `AppUrl`, `GatewayUrl`, `CognitoUserPoolId`, `CognitoClientId` and `CognitoTokenUrl`. The client's secret is never an output: `insureco env pull` reads it from Cognito.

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

The app and the app target each reserve 10 copies, since each app call through the Gateway runs both, and the context and memory targets 5 each. Lambda keeps a minimum of each account's concurrency unreserved, so an account whose limit is only 10 (the one behind the `AIOps` profile, for now) can reserve none. There, `diff` and `deploy` take `-c reservedConcurrency=off` (only `off` is recognised), which turns off all four reservations, and the account's own limit caps all its functions together at 10 at once:

```
npx cdk deploy InsurecoDevApp -c env=dev -c reservedConcurrency=off
```

The app stack needs the data stack deployed and `db-init` run first, since the app reads the `insureco_app` secret on its first request.

After the first deploy, put the OpenAI key in its secret yourself, so it never passes through anyone else. The memory Lambda reads it on a copy's first call:

```
aws secretsmanager put-secret-value --secret-id insureco-dev/openai-key --secret-string "$OPENAI_API_KEY"
```

If Transaction Search is already on in the account, `cdk import` it into `insureco-account` first. Then activate `project` as a cost allocation tag in Billing, or the budget's tag filter sees nothing.

## Fill the database

`db-init` runs as the master user, whose password RDS manages in Secrets Manager. Build the URL in your shell, from the repo root, and never write it to a file. The password must be percent-encoded:

```
export ADMIN_DATABASE_URL="postgresql://postgres:<password>@<cluster endpoint>:5432/insureco?sslmode=verify-full&sslrootcert=$PWD/infra/certs/global-bundle.pem"
uv run --no-env-file insureco db-init
unset ADMIN_DATABASE_URL
```

Run it again after the worker first starts, so `insureco_memory` can read the store tables. `--rotate` gives every role a new password.

Each role's URL holds the absolute path of `infra/certs/global-bundle.pem` on the machine that ran `db-init`. Whoever reads a URL (the Lambda, `insureco env pull`, `--env dev`) points it at the bundle beside its own code with `insureco.connect.with_ca_bundle`.

## The zips

`cdk synth`, `diff` and `deploy` build the four functions' zips on this machine (`bundle.py`), with no Docker, so they need `npm` and `uv` on the PATH and refuse to run without them. The app's zip is:

1. `npm ci && npm run build` in `dashboard/`.
2. The `server` dependency group's locked wheels, for `aarch64-manylinux_2_28` and Python 3.12 (Lambda's python3.12 runs on Amazon Linux 2023). `manylinux2014` won't do: `argon2-cffi-bindings` has no arm64 wheel for it.
3. `src/backend`, `src/insureco`, `src/evals/__init__.py` and `src/evals/scoring.py`, the plans and the claims manual from `context/`, `dashboard/dist` and `infra/certs/global-bundle.pem`, in the repo's layout. The function sets `PYTHONPATH=/var/task/src:/var/runtime`, so the app finds its files where it does locally.

It comes to about 216 MB unzipped; bundling refuses anything over 240 MB, since Lambda unzips at most 250 MB.

The context Lambda's zip holds the `context` group's wheels, `src/context_layer`, the shared `insureco` modules it uses and the seven `context/` files, so a change to those files ships with a deploy (about 9 MB). The memory Lambda's zip holds the `memory` group's wheels, `src/memory_store`, the shared `insureco` modules it uses and the CA bundle (about 110 MB). The app target's zip holds the `app_target` group's wheels (`httpx`, `pydantic`, `boto3`), `src/app_target` and the shared `insureco` modules it uses. The context and memory targets' tool schemas are generated at synth from the functions' signatures, and the app target's from the app's own routes and request models (`tool_schemas.py`).

`make check` synths with `-c bundle=skip`, which builds no zip and so needs no network. Never deploy with it: the function would have no wheels.

## Working against the deployed app from the laptop

```
uv run insureco seed --env dev            # the deployed database, as insureco_app
uv run insureco set-password HND-01 --env dev
uv run insureco env pull --env dev        # the app's URL and key, AGENT_DATABASE_URL, GATEWAY_URL and the COGNITO_* three into .env
uv run --env-file .env insureco worker    # on the Gateway route, since GATEWAY_URL is set
uv run insureco env clear                 # back to all-local
```

`--env dev` reads the `insureco_app` secret, so `DATABASE_URL` never sits in `.env`. With `GATEWAY_URL` in `.env` the worker takes the Gateway route: it gets a token and lists the Gateway's tools when it starts, and exits if either fails. Remove `GATEWAY_URL` from `.env` to work the deployed app on the direct route. Run `db-init` again after the worker first sets up memory, or the memory Lambda can't read the store's tables and finds nothing. `reset` takes the database's name: `insureco reset --confirm insureco --env dev`.

## Tear down

The app stack has no protection: `npx cdk destroy InsurecoDevApp -c env=dev`. Destroying and redeploying it generates new agent keys and a new Cognito client, and empties the OpenAI key's secret: put the key back and run `insureco env pull --env dev` again after it.

The data stack: turn termination protection off, then destroy:

```
aws cloudformation update-termination-protection --no-enable-termination-protection --stack-name insureco-dev-data
npx cdk destroy InsurecoDevData -c env=dev
```

If a redeploy says a secret's name is still taken (Secrets Manager can keep a deleted secret's name for up to 30 days), run `aws secretsmanager delete-secret --force-delete-without-recovery --secret-id insureco-dev/database/<role>` for each role.
