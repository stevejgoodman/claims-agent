# What can AgentCore Gateway do for identity and policy?

Research for [issue #9](https://github.com/stevejgoodman/claims-agent/issues/9). Read on 2026-12-08 from AWS documentation (AgentCore Developer Guide, Control API reference, CDK reference, pricing page, Cognito Developer Guide). AWS ML/Security blog posts are cited only where they add detail the guide lacks, and are marked **(blog)**.

## Short answer

AgentCore Gateway can do almost all of what INTENT asks, with two gaps the spec has to close:

1. **It fits.** The FastAPI app becomes an **OpenAPI target**, and every `operationId` becomes an MCP tool. The local LangChain agent calls the Gateway over MCP (streamable HTTP at `/mcp`) with a **Cognito client-credentials JWT**. The Gateway reaches the app with an **API key** held in AgentCore Identity. **Policy in AgentCore** (Cedar, default-deny, forbid-wins) checks every `tools/call`, including tool arguments such as `amount > 1000`. A denied call comes back as an ordinary MCP tool result with `isError: true`, not as an HTTP error, so the agent sees it as a refusal.
2. **Gap: "only its own claim / own customer".** Cedar only sees the JWT claims (as principal tags) and the tool arguments. It cannot look anything up in our database. To scope by claim, the claim id (and customer id) must be in the token, compared against `context.input.claim_id`. Alternatively a REQUEST interceptor Lambda enforces it, or the app keeps enforcing it. All three are workable (details below).
3. **Gap: "a refused payment waits for handler sign-off".** Policy only says no. It has no "hold" outcome. The hold must stay in the app: the app already holds over-limit payouts. The Gateway's `forbid` is a second fence on top of it, not a replacement.
4. **Reachability.** The Gateway is an AWS-hosted service. It cannot call `localhost:8000`. The app needs a public HTTPS URL, or a VPC private endpoint for the target.

## 1. Target types

| Target type | Outbound auth to the target | Fit for us |
|---|---|---|
| **OpenAPI** (3.0/3.1 spec; each `operationId` → tool) | None, OAuth (2LO client-credentials or 3LO), **API key** (header or query), IAM SigV4 (only if behind API Gateway / Lambda Function URL / another Gateway), JWT-SVID (Preview) | **Best fit.** FastAPI already generates OpenAPI. |
| Lambda | Gateway service role (IAM) only | Possible for context-layer lookups, but would duplicate app logic. |
| Smithy | IAM / OAuth / API key; built-in AWS service models only | Not relevant. |
| MCP server (URL) | OAuth / API key / passthrough | Option if `context/` is later exposed as its own MCP server. |
| API Gateway REST stage | per stage | Only if the app is put behind API Gateway. |

Sources: [OpenAPI schema targets – Authorization strategy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-schema-openapi.html); [Target set up (console help)](https://docs.aws.amazon.com/help-panel/bedrock-agentcore/latest/console/hp-gateway-target-set-up.html); [CDK `aws_bedrockagentcore` README – target types](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_bedrockagentcore-readme.html).

- Tool names on the Gateway are `<TargetName>___<operationId>` (three underscores). Cedar actions use the same name, e.g. `AgentCore::Action::"RefundTarget___process_refund"` ([Policy getting started](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-getting-started.html)). Our `operationId`s become part of the policy surface, so they need stable, deliberate names.
- Tool argument types in Cedar come from the OpenAPI schema ([CLI tutorial](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-cli-get-started.html)), so `amount` must be a `number` in the spec for `context.input.amount > 1000` to type-check.
- **Private reachability:** OpenAPI targets accept a `privateEndpoint` (VPC Lattice managed resource) so the Gateway can reach an app inside a VPC. Data egress to customer VPCs costs $0.006/GB ([VPC egress for targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-vpc-egress.html); [pricing](https://aws.amazon.com/bedrock/agentcore/pricing/)). An ALB or EC2 endpoint can't use IAM outbound auth, so use the API key there ([OpenAPI targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-schema-openapi.html)).

## 2. Inbound auth (agent → Gateway)

Supported `authorizerType`s ([Set up inbound authorization](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)):

- **`CUSTOM_JWT`**: any OIDC / RFC 8414 provider (Cognito, Okta, Auth0…). Configured with `discoveryUrl` plus `allowedClients` (checks `client_id`), `allowedAudience` (checks `aud`), allowed scopes, and required custom claims. 401/403 responses carry a `WWW-Authenticate` header for MCP clients.
- **`AWS_IAM`**: SigV4 with `bedrock-agentcore:InvokeGateway`.
- **Offloaded:** `AUTHENTICATE_ONLY` (SigV4 verified, no authz) and `NONE` (no auth at all). Authorization must then be done by a policy engine, an interceptor, or the target. AWS says not to use `NONE` for convenience in testing.

**There is no native inbound API-key mode.** INTENT's "agent identifies itself with an API key" maps onto:
- **(Recommended)** a Cognito app client using the **client-credentials grant**. The client id/secret stand in for "the agent's key", and the agent exchanges them for a short-lived JWT. The JWT `sub`/`client_id` becomes the Cedar principal (`AgentCore::OAuthUser`), and its claims become principal tags ([Policy core concepts](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html); [Policy conditions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-conditions.html)).
- or `NONE` plus a REQUEST interceptor that checks an API key header. This is possible but hand-rolled and against AWS guidance.

JWT claims (including `sub`) are logged to CloudTrail, so keep PII out of them ([inbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)).

## 3. Outbound credentials (Gateway → our FastAPI app)

For an OpenAPI target: **API key** (header name configurable) or **OAuth 2LO**, stored as a credential provider in **AgentCore Identity** in the same account and Region. Identity costs nothing extra when used through Gateway ([OpenAPI targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-schema-openapi.html); [outbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-outbound-auth.html); [pricing](https://aws.amazon.com/bedrock/agentcore/pricing/)).

The API key option is the closest match to Phase 1: the app keeps checking `CLAIMS_AGENT_API_KEY` exactly as today. The Gateway holds the key, and the local agent then needs only Cognito credentials. "The key never stands in for a handler" is unaffected, because handler routes are not exposed as Gateway tools.

`JWT_PASSTHROUGH` (forward the inbound JWT) exists, but AWS calls it non-production and recommends on-behalf-of token exchange instead ([inbound auth – onboard an existing runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)).

## 4. Policy in AgentCore (Cedar) on tool arguments

How it works ([Authorization flow](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-authorization-flow.html); [Core concepts](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html)):

- Every `tools/call` becomes a Cedar request with these parts:
  - `principal`: `OAuthUser` from the JWT `sub`, with JWT claims as **tags**.
  - `action`: the tool name.
  - `resource`: the Gateway ARN.
  - `context.input`: the **tool arguments**.
- **Default-deny, forbid wins.** Policies must name a specific Gateway ARN, because wildcard resources are rejected. They are validated against a Cedar schema auto-generated from the tool schemas, and automated reasoning flags always-allow and always-deny policies.
- **Modes:** `LOG_ONLY` (trace would-allow/deny) or `ENFORCE`. Mode is set on the gateway's `policyEngineConfiguration`, and the CLI now defaults to `ENFORCE` ([mode](https://docs.aws.amazon.com/sdk-for-kotlin/api/latest/bedrockagentcorecontrol/aws.sdk.kotlin.services.bedrockagentcorecontrol.model/-gateway-policy-engine-configuration/mode.html); [CLI breaking changes](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-cli-migration-breaking-changes.html)).
- **Scope:** Policy applies to **MCP tools only**. Prompts and resources are always allowed ([Use a gateway with Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/use-gateway-with-policy.html)).
- **`tools/list` is filtered.** A tool is listed if *some* call to it could be permitted, so listing does not mean a given call will pass (same page).
- **Missing tags/attributes:** a policy that reads a missing tag errors and is skipped. A skipped `permit` grants nothing, but a skipped `forbid` blocks nothing, so guard each read with `hasTag` / `has` **(blog: [Okta XAA part 2](https://aws.amazon.com/blogs/machine-learning/govern-ai-agent-access-with-okta-cross-app-access-and-amazon-bedrock-agentcore-part-2/))**. If any policy failed to become `ACTIVE`, the engine denies everything.

Sketch for our rules (action names illustrative):

```cedar
// Pay only up to the approval limit (a forbid, so it beats any broader permit)
forbid(principal, action == AgentCore::Action::"claims___pay_claim",
       resource == AgentCore::Gateway::"<arn>")
when { context.input has amount && context.input.amount > 1000 };

// Agent may act only on the claim its token was issued for
permit(principal is AgentCore::OAuthUser,
       action in [AgentCore::Action::"claims___get_claim", AgentCore::Action::"claims___record_decision",
                  AgentCore::Action::"claims___pay_claim"],
       resource == AgentCore::Gateway::"<arn>")
when { principal.hasTag("claim_id") && context.input has claim_id
       && context.input.claim_id == principal.getTag("claim_id") };
```

**The $1,000 limit is a setting in INTENT, but in Cedar it is a literal.** Changing the setting means rewriting or redeploying the policy (policies are created asynchronously and validated). Alternatively, the limit can live in a token claim or be injected by an interceptor. The spec must pick the source of truth, and keep app and policy in sync.

**Claim/customer scoping options** (Cedar has no database lookup):
- (a) **Per-claim token claims.** The agent requests a client-credentials token per claim with `aws_client_metadata={"claim_id":…,"customer_id":…}`. A Cognito pre-token-generation trigger (V3_0, needed for M2M) copies these into the access token ([Cognito token endpoint](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html); [Pre token generation trigger](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html)). Cedar then compares them to `context.input`. Caveat: the agent process mints its own scope, so this guards against the *model* straying, not a compromised agent host. That matches the INTENT threat (model-driven calls).
- (b) **REQUEST interceptor** looks up the claim → customer mapping and rejects mismatches, or injects `customer_id` for Cedar to check. Interceptors run **before** Cedar **(blog: [Policy + interceptors](https://aws.amazon.com/blogs/machine-learning/secure-ai-agents-with-policy-and-lambda-interceptors-in-amazon-bedrock-agentcore-gateway/); [KB fine-grained access](https://aws.amazon.com/blogs/machine-learning/fine-grained-access-control-for-amazon-bedrock-managed-knowledge-base-tools/))**.
- (c) **Temporal policies** (Dogwood, a Cedar superset) evaluate session history keyed by the `x-amzn-bedrock-agentcore-policy-session-id` header that the caller supplies. One example is "a value passed into one call must match what an earlier call returned", e.g. lock a session to the first `claim_id` it touched. Limits: at most one concurrent authorization per session, a 24h look-back, and sessions are invalidated on any policy change ([Policy sessions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-session-based-temporal.html); [Use a gateway with Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/use-gateway-with-policy.html); [FAQ](https://aws.amazon.com/bedrock/agentcore/faqs/); **(blog: [temporal policies](https://aws.amazon.com/blogs/machine-learning/securing-ai-agents-with-temporal-policies-in-amazon-bedrock-agentcore/))**). Whether a client-supplied session id is trustworthy outside AgentCore Runtime needs checking ("Header verification and non-Runtime deployments" section of the sessions page, not read in full).

Whichever is chosen, the app should **keep its own checks** ("either way" in INTENT), because the direct path has no Gateway.

## 5. How refusals reach the caller

A Policy denial is a normal JSON-RPC **result** with `isError: true` ([Use a gateway with Policy – Policy responses](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/use-gateway-with-policy.html)):

```json
{"jsonrpc":"2.0","id":"…","result":{"isError":true,"content":[{"type":"text",
 "text":"AuthorizeActionException - Tool Execution Denied: Tool call not allowed due to policy enforcement [No policy applies to the request (denied by default).]"}]}}
```

- Auth failures are different: HTTP **401** (no or invalid token) and **403** (`insufficient_scope`) ([inbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html)).
- An interceptor can short-circuit with its own `transformedGatewayResponse`, which the Gateway returns immediately ([Interceptor types](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors-types.html)). Shape that as an `isError` result too, for consistency.
- The agent can tell a refusal apart by the `AuthorizeActionException` prefix and record it as a refusal step (INTENT: "each refusal, standing out").
- "A payment it refuses waits for a handler's sign-off" is **not** something Policy can do. The spec should keep the hold in the app. The app already parks over-limit approvals for sign-off, and the handler's sign-off pays directly (not via Gateway). Policy's `forbid` then guarantees the agent's pay tool can never move more than the limit.

## 6. Interceptors

([Using interceptors](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors.html); [Configuration](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors-configuration.html); [Types](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors-types.html))

- At most **one REQUEST** and **one RESPONSE** Lambda per gateway. They work with all target types and receive the MCP body under `mcp`.
- Request headers (including the JWT) are passed only with `passRequestHeaders: true`, which the CDK docs advise leaving off unless needed.
- Uses: custom authz, enrichment, redacting responses, filtering `tools/list`. Lambdas should be idempotent, because the Gateway may retry them.
- Uses for us: claim/customer scoping (option b above); stripping fields from context-layer responses. They are not needed for the $1,000 rule.

## 7. Pricing (us regions, [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/))

| Item | Price |
|---|---|
| Gateway API invocations (ListTools, InvokeTool, Ping) | $0.005 / 1,000 |
| Gateway semantic search / tool indexing | $0.025 / 1,000 searches; $0.02 / 100 tools/month (optional) |
| Policy authorization request | $0.000025 each; first 100 temporal policies per engine add no charge |
| Policy NL authoring | $0.13 / 1,000 input tokens (optional) |
| Identity (via Gateway) | no extra charge |
| VPC egress to targets | $0.006 / GB |
| Interceptor Lambda, Cognito | billed at their own rates |

A labeled-set eval of ~50 claims × ~10 tool calls costs about **$0.01–0.02** in Gateway+Policy fees. This is negligible next to model tokens. There is no idle/hourly charge for the Gateway itself.

## 8. Regions and quotas

- **Gateway, Identity and Policy** are all available in us-east-1, us-east-2, us-west-1, us-west-2, eu-west-1/2/3, eu-central-1 and most others. Policy is **not** available in the China regions ([Supported Regions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html)). Policy NL-authoring/guardrails use cross-region inference within a geography ([CRIS](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/cross-region-inference.html)).
- **Quotas** ([Quotas](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html)):
  - 100 targets per gateway and 1,000 tools per target.
  - **15-minute invocation timeout** (not adjustable).
  - 6 MB payload.
  - 2,000 TPS tool-call/list per gateway, and 10,000 concurrent connections.

  Our dispatches of up to 25 claim agents are far inside these limits.

## 9. Can a local LangChain 1.x agent use it?

Yes. The Gateway is a standard MCP server over **streamable HTTP** at `https://<gatewayId>.gateway.bedrock-agentcore.<region>.amazonaws.com/mcp` ([endpoints](https://docs.aws.amazon.com/general/latest/gr/bedrock_agentcore.html); [Use a gateway with Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/use-gateway-with-policy.html)). AWS documents `langchain-mcp-adapters` with `load_mcp_tools(session)` feeding `langchain.agents.create_agent` (the example uses `mcp-proxy-for-aws` for SigV4; with `CUSTOM_JWT` you'd pass an `Authorization: Bearer` header instead) ([AWS MCP Server setup – LangGraph](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/aws-mcp-server.html)). AWS also lists LangGraph among the Gateway's compatible clients **(blog: [SRE assistant](https://aws.amazon.com/blogs/machine-learning/build-multi-agent-site-reliability-engineering-assistants-with-amazon-bedrock-agentcore/))**.

**To verify in the build (not confirmed from primary sources here):**
- How `langchain-mcp-adapters` surfaces `isError: true`. It likely raises `ToolException`; confirm that `create_agent`'s tool-error handling returns it to the model as a ToolMessage rather than crashing the run.
- Token refresh for long dispatches. Cognito client-credentials tokens default to a 1h lifetime, and INTENT says credentials are read per request.

## Implications for the Phase 2 spec

- **Shape.** The local agent uses an MCP client with a Cognito M2M JWT to reach the Gateway (`CUSTOM_JWT`, `allowedClients` = agent client). The Gateway calls the FastAPI **OpenAPI target** with an API key from AgentCore Identity, plus a Policy engine in `ENFORCE`. Handler endpoints are left out of the OpenAPI spec given to the Gateway.
- **The app stays the system of record for rules.** The over-limit hold and sign-off, claim/customer scoping, and the section-14 record check all stay there. Policy is a second, deterministic fence that the model cannot talk past. This keeps the no-Gateway path correct.
- **Decisions still open (feed into #10–#12):**
  - (1) Which claim-scoping mechanism to use: per-claim token claims vs interceptor vs temporal session.
  - (2) Where the $1,000 setting lives so app and Cedar can't drift.
  - (3) App hosting so the Gateway can reach it: public HTTPS vs VPC Lattice private endpoint.
  - (4) Whether context-layer and memory tools go through the same OpenAPI target or a separate MCP-server target.
  - (5) Roll out in `LOG_ONLY` first.
