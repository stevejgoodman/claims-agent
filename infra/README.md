# InsureCo's AWS infrastructure

CDK in Python, deployed from the laptop with the `AIOps` SSO profile in us-east-1. Two stacks so far (brief 4b adds the app stack):

- `insureco-account`: Transaction Search and the $20 monthly budget. Once per account.
- `insureco-<env>-data`: the Aurora cluster and the three role secrets. Termination protection is on.

## Set up

1. `aws sso login --profile AIOps`, then `export AWS_PROFILE=AIOps AWS_REGION=us-east-1`.
2. `cp local.example.json local.json` and fill it in: your account id, the budget email, and the default VPC's id, availability zones and subnet ids. `local.json` is git-ignored. `cdk` refuses to run if its account differs from the credentials'.
3. `cd infra && npm ci`.

Every command takes `-c env=dev`, and `npx cdk` is the pinned CLI.

## Deploy

```
npx cdk bootstrap            # once per account, if CDKToolkit is missing
npx cdk diff -c env=dev
npx cdk deploy insureco-account insureco-dev-data -c env=dev
```

If Transaction Search is already on in the account, `cdk import` it into `insureco-account` first. Then activate `project` as a cost allocation tag in Billing, or the budget's tag filter sees nothing.

## Fill the database

`db-init` runs as the master user, whose password RDS manages in Secrets Manager. Build the URL in your shell and never write it to a file:

```
export ADMIN_DATABASE_URL="postgresql://postgres:<password>@<cluster endpoint>:5432/insureco?sslmode=verify-full&sslrootcert=$PWD/certs/global-bundle.pem"
uv run --no-env-file insureco db-init
```

Run it again after the worker first starts, so `insureco_memory` can read the store tables. `--rotate` gives every role a new password.

Each role's URL holds the absolute path of `certs/global-bundle.pem` on the machine that ran `db-init`. Brief 4b must rewrite it for the Lambda, and bundle `src/insureco/connect.py` with the app.

## Tear down

Turn termination protection off, then destroy:

```
aws cloudformation update-termination-protection --no-enable-termination-protection --stack-name insureco-dev-data
npx cdk destroy insureco-dev-data -c env=dev
```

Secrets Manager keeps a deleted secret's name for 30 days. Before redeploying, run `aws secretsmanager delete-secret --force-delete-without-recovery --secret-id insureco-dev/database/<role>` for each role.
