# Phase 2's infrastructure is CDK in Python

Phase 2's AWS resources are defined with the AWS CDK in Python, in `infra/`, and deployed from the developer's laptop with `cdk deploy` through the `AIOps` SSO profile. They are:
- the app's Lambda and Function URL
- Aurora and its secrets
- Cognito with its pre-token trigger
- the AgentCore Gateway with its three targets, API-key credential provider, Policy engine and placeholder Policy
- the context-layer and memory Lambdas
- Transaction Search and a budget

L2 constructs are used where they cover our settings, including `aws_cdk.aws_bedrockagentcore` (`Gateway`, `GatewayTarget`, `ToolSchema`, `LambdaTargetConfiguration`) for the AgentCore resources. L1 `Cfn*` constructs fill any gap, such as the Policy engine or `exceptionLevel` if the L2 lacks them. CloudFormation supports all of these resources. (L2 use amended in [How are the context-layer and memory Lambdas packaged and deployed?](https://github.com/stevejgoodman/claims-agent/issues/27).)

There are three stacks:

| Stack | Holds | Protection |
|---|---|---|
| `insureco-account` | Transaction Search (one per account) and the budget | none |
| `insureco-<env>-data` | Aurora and the database role secrets | termination protection |
| `insureco-<env>-app` | everything else | none |

The app stack reads the data stack's secrets by name rather than through CloudFormation exports, so removing a reference can't deadlock a deploy. Phase 2 has one environment, `dev`. The environment name is a context value, so a second one is a parameter, not a rewrite.

Undercover, the reference design we follow, has no infrastructure-as-code for any of this. Its labs create each resource with idempotent boto3 notebook cells, name everything `undercover-*`, tag it, and tear the AgentCore pieces down by hand each day.

We rejected:
- **Undercover's boto3 scripts.** Phase 2 has about 25 resources, including Aurora, Cognito's trigger, secrets and IAM grants. Hand-written create-or-update and teardown for each would be ours to keep correct, with no diff and no drift check.
- **The AgentCore CLI's CDK app.** It is TypeScript and built around the AgentCore Runtime, which is Phase 3, and it would add Node and TypeScript to a Python repo.
- **Terraform.** Its AWS provider's AgentCore coverage was unverified, and we have no skill for it.

## Consequences

- Two values can't be read from the deployed app inside one deploy without a loop:
  - **The Gateway's OpenAPI file** is generated at synth from the same code that `/agent` serves, and inlined into the target, rather than read from the running app.
  - **The allowed origin** is checked by the app as same-origin when deployed, because a Lambda's environment can't refer to its own Function URL. `APP_ORIGINS` is used only locally.
- The app's zip is built by CDK local bundling, with no Docker: the dashboard's `npm` build, then uv-installed arm64 wheels, then the source.
- Stack outputs reach the laptop through `insureco env pull`, which writes them into `.env`. `insureco env clear` removes them, so the agent falls back to calling the app directly and to SQLite.
- Left standing while idle, the stacks cost about $7 a month (Aurora storage, its public IPv4 and the secrets), so there is no routine teardown.
- The account id is checked against local, uncommitted config and never committed.

Decided in [Which infra-as-code tool builds Phase 2, and which environments does it make?](https://github.com/stevejgoodman/claims-agent/issues/26).
