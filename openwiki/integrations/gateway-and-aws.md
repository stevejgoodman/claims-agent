---
type: integration architecture
title: AgentCore Gateway, Cognito, Lambda Targets, and AWS Infrastructure
description: Describes the CDK stacks and deployed AWS path for authenticated AgentCore Gateway MCP calls. Covers Cognito client-credential metadata, target boundaries, secrets, policy mode, tracing, bundling, and operational failure behavior.
tags: [AWS, AgentCore Gateway, Cognito, CDK, Lambda, MCP, security]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-90989babd12319deaaa5fdae
    resource: repo://infra/account_stack.py
  - id: openwiki-source-aecb5d20713089a466c4ed4a
    resource: repo://infra/app_stack.py
  - id: openwiki-source-ee383815c5f492714ab08acb
    resource: repo://infra/app.py
  - id: openwiki-source-ab426f1f4857f4cd4a147426
    resource: repo://infra/bundle.py
  - id: openwiki-source-28ed5d2bd97683b6cd8ea7f2
    resource: repo://infra/data_stack.py
  - id: openwiki-source-b4dd35b405ae216c1d89ac03
    resource: repo://infra/gateway.py
  - id: openwiki-source-9d89c22e7f40f4e9fc553d57
    resource: repo://infra/pre_token.py
  - id: openwiki-source-8689255406d37088c6242ff7
    resource: repo://infra/tool_schemas.py
  - id: openwiki-source-d5af7c2a0a3251498b720a45
    resource: repo://src/agent/gateway.py
  - id: openwiki-source-ec7fa06b8fcea650bccfeca3
    resource: repo://src/agent/mcp_calls.py
  - id: openwiki-source-d69e60cd50ff88be1d4086c2
    resource: repo://src/agent/tokens.py
  - id: openwiki-source-cd9ad7088647ef01db7acc24
    resource: repo://src/context_layer/lambda_handler.py
  - id: openwiki-source-575e40d140b414697cda2bfc
    resource: repo://src/insureco/lambda_target.py
  - id: openwiki-source-2555eedd1b0c70d40a6cb5c1
    resource: repo://src/insureco/names.py
  - id: openwiki-source-73503504d2c5c5a0246562a5
    resource: repo://src/memory_store/lambda_handler.py
  - id: openwiki-source-89f3efc16e7dfc817f67b21e
    resource: repo://tests/agent/test_gateway_route.py
  - id: openwiki-source-4d711d4857862bf297be272b
    resource: repo://tests/infra/test_app_stack.py
  - id: openwiki-source-85b80226ad0da3f2552a41ec
    resource: repo://tests/infra/test_gateway.py
  - id: openwiki-source-a9ec4751a2b4e79f74ea2378
    resource: repo://tests/infra/test_lambda_targets.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# AgentCore Gateway, Cognito, Lambda Targets, and AWS Infrastructure

The deployed Gateway is owned by the environment app stack (`insureco-dev-app` today), not by a separate Gateway stack. It exposes the agent's MCP route, authenticates Cognito access tokens, and dispatches to exactly three targets: `app`, `context`, and `memory`. The app target is an OpenAPI target backed by the claim application's public Lambda Function URL; the other two are Lambda targets. The Gateway's target names become MCP tool prefixes such as `app___get_claim` and `memory___search_memory`.

This page complements [agent runtime](../architecture/agent-runtime.md) with the AWS boundary and [local and deployed operations](../operations/local-and-deployed.md) with deployment mechanics.

## Stack ownership and deployment boundary

`infra/app.py` synthesizes three stacks for the selected environment (currently `dev`), using the account and region from `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION`:

- **`insureco-account` (`InsurecoAccount`)** owns account-wide Transaction Search configuration and the tagged monthly budget. Transaction Search indexes 100% of spans and its resources are retained so deleting the stack does not turn the account feature off. The budget is USD 20 monthly, filtered to the `project=insureco` tag, with actual-at-80%- and forecasted-at-100%-notifications.
- **`insureco-<env>-data` (`InsurecoData`)** owns the Aurora PostgreSQL cluster and empty, named role secrets. The cluster is Aurora PostgreSQL 17.9 Serverless v2, can pause after five idle minutes, and forces TLS. The app and memory functions consume the role-specific URLs; they do not receive database resources through CloudFormation exports.
- **`insureco-<env>-app` (`InsurecoApp`)** owns the application Lambda and Function URL, the generated direct and Gateway agent keys, Cognito user pool/client/domain, the context and memory functions, and the AgentCore Gateway with its policy, targets, logs, and outputs.

The app Function URL deliberately has `AuthType.NONE`; the application’s own API-key and route guards remain the gate for requests arriving through the Gateway. The Gateway supplies the `insureco-dev/agent-key/gateway` secret as `X-API-Key` without a `Bearer` prefix. The app stack emits `AppUrl`, `CognitoUserPoolId`, `CognitoClientId`, `CognitoTokenUrl`, and `GatewayUrl` as outputs rather than cross-stack exports.

```mermaid
flowchart TD
    Account["insureco-account: budget and Transaction Search"]
    Data["insureco-env-data: Aurora and role secrets"]
    App["insureco-env-app: app, Cognito, Gateway, targets"]
    Account --> Observability["account-wide observability"]
    Data --> App
    App --> Gateway["AgentCore Gateway"]
    Gateway --> AppTarget["app target: Function URL plus X-API-Key"]
    Gateway --> Context["context target: context Lambda"]
    Gateway --> Memory["memory target: memory Lambda"]
```

*Topology of CDK ownership and the three Gateway target boundaries.*

### Bundling and concurrency

`infra/bundle.py` builds separate Python 3.12 ARM64 Lambda assets locally with `uv` (and `npm` for the app dashboard), preserving the repository layout under `/var/task`. It installs locked dependency groups for the `aarch64-manylinux_2_28` platform, copies only each function’s source/data set, omits caches, and rejects an unzipped asset over 240 MiB before Lambda’s 250 MiB limit. `-c bundle=skip` skips CDK bundling, which is useful when an existing asset is sufficient for synthesis but does not build a deployable new zip.

Reserved concurrency is enabled by default: 10 for the app and 5 for both Gateway Lambda targets. `-c reservedConcurrency=off` removes those reservations. The app has 1024 MiB and a 60-second timeout; context has 512 MiB and 30 seconds; memory has 1024 MiB and 60 seconds. All three are ARM64 Python 3.12 functions with active X-Ray tracing and seven-day log groups.

## Cognito token flow and per-attempt metadata

The app stack creates an Essentials-plan Cognito user pool with:

- resource server `insureco` and one scope, `insureco/agent`;
- one confidential client with a generated secret and client-credentials OAuth flow;
- a Cognito domain and a 60-minute access-token lifetime; and
- a V3 pre-token-generation trigger deployed from `infra/pre_token.py`.

The trigger receives the token request’s `aws_client_metadata`, copies non-empty `claim_id` and `customer_id` values into the access token, and adds no such claims when the request has no metadata. The client asks for a token with `grant_type=client_credentials`, the `insureco/agent` scope, and JSON metadata only for an attempt token. Client ID and secret are sent as HTTP Basic authentication. Tokens remain in process memory and are never checkpointed.

```mermaid
sequenceDiagram
    participant Worker as Claim agent
    participant Cognito as Cognito token endpoint
    participant Trigger as Pre token trigger
    participant Gateway as AgentCore Gateway
    participant Target as Gateway target
    Worker->>Cognito: POST client_credentials with scope
    Worker->>Cognito: aws_client_metadata claim_id and customer_id
    Cognito->>Trigger: token request metadata
    Trigger-->>Cognito: access token claims when metadata is present
    Cognito-->>Worker: access token and expires_in
    Worker->>Gateway: MCP request with Bearer token and traceparent
    Gateway->>Target: authenticated tool invocation
    Target-->>Gateway: tool result or target error
    Gateway-->>Worker: MCP result
```

*Client-credential acquisition and one authenticated Gateway tool call.*

`GatewayRoute.for_claim` creates a fresh `AttemptToken` for each claim/customer pair. It renews when less than five minutes remain, and retries once with a newly acquired token after a 401 or 403. A second authorization failure becomes `GatewayFailed`; the worker does not fall back to direct calls when the Gateway is configured. The startup check lists tools and fails if any expected app, context, memory, or payment tool is missing.

## Gateway policy and target boundaries

The Gateway uses a Cognito custom JWT authorizer whose allowed client is the stack’s one Cognito client. It supports MCP protocol versions `2025-11-25`, `2025-06-18`, and `2025-03-26`, and emits DEBUG-level exceptions. The policy engine is explicitly configured in **`LOG_ONLY`** mode. The deployed placeholder policy permits the authenticated client on the Gateway and records policy decisions; it does **not** actively deny calls. The Cedar comments document future ENFORCE rules—restricting model tools and payment, matching token/customer metadata, and limiting payments over 1000.0—but those rules are not active authorization behavior today.

The three targets have distinct responsibilities:

1. **`app`** is the six-operation OpenAPI surface generated from the application routes: `get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, `record_decision`, and `pay_claim`. AgentCore Identity supplies the app’s generated Gateway key in the `X-API-Key` header. The app’s own validation and authorization still determine whether an operation succeeds.
2. **`context`** is only the context layer’s lookup set. AgentCore invokes `context_layer.lambda_handler.handler`; the handler reads the tool name from `bedrockAgentCoreToolName` in Lambda client context and dispatches through `context_layer.tools.LOOKUPS`. It has no secret access.
3. **`memory`** is only `search_memory`. Its handler dispatches through the same shared target adapter, validates inputs, and searches Aurora as the `insureco_memory` role. It reads only the environment-specific database URL and manually populated OpenAI key. It opens a Postgres connection per invocation and returns an empty result with a warning if the memory tables have not yet been initialized.

The context and memory schemas are generated at synth time from the callable signatures, while the Lambda adapter validates the actual event again. An unknown operation or invalid inputs becomes a plain target refusal rather than an unvalidated function call. Lambda targets use Gateway IAM-role credentials; the Gateway role invokes only those two functions and reads no project secret directly. The app’s API-key provider is the only Gateway credential provider for the OpenAPI target.

## Secrets, data, and lifecycle

Secret ownership is intentionally split:

- app route keys are generated as 40-character, punctuation-free secrets (`direct` and `gateway`) and readable by the app function;
- the Gateway target reads the Gateway key through AgentCore Identity’s provider mechanism, whose generated secret grant is constrained to the AgentCore Identity prefix rather than the project secret name;
- the memory function reads `insureco-<env>/database/insureco_memory` and `insureco-<env>/openai-key`; the OpenAI secret is created empty and must be populated by an operator; and
- the data stack creates empty role URL secrets, which the database initialization workflow fills.

The memory Lambda caches secret-derived configuration on a warm execution environment, but creates and closes a database connection around each search. The app and memory database URLs include the bundled CA certificate, and Aurora enforces TLS. A missing OpenAI key or database secret therefore fails the target’s backend operation rather than silently using an alternate credential.

## Tracing, logs, and failure semantics

The worker injects the current OpenTelemetry `traceparent` alongside `Authorization`, allowing Gateway and downstream application spans to join the claim trace. Gateway application logs are delivered to `/aws/vendedlogs/bedrock-agentcore/gateway/insureco-<env>-gateway` with seven-day retention; Gateway traces are delivered to X-Ray. Account-level Transaction Search indexes spans, including policy decisions, while the app and both target Lambdas have active tracing.

MCP `isError` results are translated according to their source: application status text becomes an application error, Lambda/Gateway input errors remain target errors, and the AgentCore policy JSON-RPC refusal becomes a Gateway refusal. Transport failure or a second 401/403 is a Gateway failure and ends the attempt. A target-level application refusal is returned to the model as the app’s text, while a policy refusal is recorded as a Gateway refusal; these distinctions are important for retry and payment state handling.

## Focused verification

The infrastructure tests assert the boundaries that are easiest to regress:

- `tests/infra/test_gateway.py` checks Cognito-only authorization, `LOG_ONLY`, exact MCP versions, the six app operations, unprefixed `X-API-Key`, exactly the context and memory Lambda targets, least-privilege Gateway IAM, seven-day Gateway logs, X-Ray delivery, and the placeholder Cedar text.
- `tests/infra/test_app_stack.py` checks Function URL unauthenticated configuration, outputs, generated keys, secret reads, default concurrency, and the explicit concurrency opt-out.
- `tests/infra/test_lambda_targets.py` checks runtime sizing, tracing, concurrency, context’s lack of secrets, and memory’s two secret reads.
- `tests/agent/test_tokens.py` and `tests/agent/test_gateway_route.py` check Cognito failure translation, Basic auth, metadata per claim/customer, near-expiry renewal, one retry after 401/403, tool routing, trace headers, and failure distinctions.

The key operational invariant is therefore: configure the Gateway for authenticated MCP access and LOG_ONLY observation, keep target credentials and secrets scoped to their owning function, and treat any future move to ENFORCE as a policy change requiring new tests for the intended Cedar rules—not as behavior already present in this deployment.
