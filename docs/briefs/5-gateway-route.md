# Brief 5: The Gateway route

Read first: [the briefs' README](README.md), briefs [2](2-agent-worker.md) and [4b](4b-aws-app.md) (built), [ADR 0001](../adr/0001-memory-search-behind-the-gateway.md), [ADR 0002](../adr/0002-per-claim-tokens-scope-the-gateway.md), [ADR 0003](../adr/0003-payment-is-a-separate-harness-call.md), [ADR 0010](../adr/0010-phase-2-infrastructure-is-cdk-in-python.md), and the amazon-bedrock and aws-cdk skills.

## Where we're heading

With `GATEWAY_URL` set, the claim agent's tool calls and every payment go through an AgentCore Gateway, so the Gateway's Policy sees each one. The Gateway has three targets: the app, the context layer and memory. In Phase 2 its Policy is a placeholder that permits everything in LOG_ONLY mode, ready for the real rules a later effort writes. Without `GATEWAY_URL`, everything works direct, as before.

## Step 1: Cognito

In `insureco-dev-app`:

1. A user pool on the **Essentials** feature plan, with domain prefix `insureco-dev-<suffix>`, one resource server, and one confidential client with client credentials only and a 60-minute access token.
2. A **V3_0 pre-token-generation trigger**, a small inline Python Lambda in `infra/`, that copies `claim_id` and `customer_id` from the token request's `aws_client_metadata` into the access token's claims.

Done when: a test calls the trigger's handler with a sample V3_0 event and gets both claims.

## Step 2: The context and memory Lambdas

Both are **Lambda targets**: the Gateway invokes the function directly with its own role. The function gets the tool's arguments as `event` and `<target>___<tool>` in `context.client_context.custom["bedrockAgentCoreToolName"]`. Each handler strips the prefix and dispatches.

1. **Context:** `src/context_layer/lambda_handler.py` over brief 2's `files.py`. Its zip holds the `context` group's packages (`pyyaml`, `pydantic`) and the seven `context/` files, so a content-only change ships with `cdk deploy insureco-dev-app`. python3.12, arm64, 512 MB, 30 s, reserved concurrency 5, X-Ray active tracing, no environment variables or secrets.
2. **Memory:** `src/memory_store/lambda_handler.py` serves `search_memory` only, with brief 2's shared module. Its zip holds the `memory` group's packages (`langgraph-checkpoint-postgres`, `psycopg[binary]`, `langchain-openai`) and the CA bundle. It reads `MEMORY_DATABASE_URL` and the OpenAI key from their secrets at cold start, opens one connection per invocation (`verify-full`, 30 s connect timeout, one retry), and uses `PostgresStore` with the shared index settings, never `setup()` and no TTL. When the store's tables are missing it returns no results and logs a warning. 1024 MB, 60 s, reserved concurrency 5, X-Ray active tracing.
3. **The OpenAI key secret** is created empty by the stack and put in by hand.
4. **Tool schemas** for both targets are generated at synth from the functions' pydantic signatures, the same ones the worker's local wrappers use.
5. Both zips use 4b's local bundling, with no Docker.

Done when: tests call each `lambda_handler` with a fake Gateway context (`tests/gateway_context.py`), the memory handler over `SqliteStore` with fake embeddings, and one opt-in `-m aurora` test searches the deployed store through `MEMORY_DATABASE_URL`, skipped when it's unset.

## Step 3: The Gateway

In `insureco-dev-app`, with the L2 `aws_bedrockagentcore` constructs where they cover our settings and L1 `Cfn*` for the gaps:

1. **Inbound:** `CUSTOM_JWT` from the Cognito pool, allowing only the agent's client.
2. **Targets**, named `app`, `context` and `memory`, so tools are `app___get_claim`, `context___lookup_term`, `memory___search_memory`:
   - `app`: an OpenAPI target whose file is generated at synth by brief 1a's function, with the Function URL as its server, and inlined. The Gateway sends the `agent-gateway` key as the `x-api-key` header from an `ApiKeyCredentialProvider` that reads its secret.
   - `context` and `memory`: the two Lambda targets.
3. **`exceptionLevel: DEBUG`**, so an app 4xx reaches the agent as "Client error: API request failed with status: 422 - {\"detail\": …}" rather than a generic error.
4. **Semantic search off. X-Ray tracing on**, with its log group kept 7 days.
5. **Its role** may invoke only the two Lambdas and read only the gateway key's secret.
6. **The Policy:** a Policy engine with one placeholder policy that permits the agent's client on every tool, created with `validationMode: IGNORE_ALL_FINDINGS` (a permit-all fails the default validation), in **LOG_ONLY** mode. A comment in the policy lists the intended rules for the later effort:
   1. an allow-list of the 13 model tools plus `pay_claim`;
   2. the agent's client only;
   3. `context.input.claim_id` and `context.input.customer_id` must match the token's claims, each read guarded by `hasTag`; context-layer tools have no scope;
   4. forbid `pay_claim` when `context.input.amount.greaterThan(decimal("1000.0"))` (an OpenAPI number is a Cedar decimal).

Done when: the stack synths, and a test asserts the targets, `exceptionLevel`, LOG_ONLY, and the Gateway role's permissions from the template.

## Step 4: The Gateway route in the worker

1. **Choosing the route:** the worker reads `GATEWAY_URL` once when it starts. Set means the Gateway route for every run it takes and every named claim; unset means direct. It sends its route on each `runs/next`.
2. **Failing loudly:** with `GATEWAY_URL` set, the worker lists the Gateway's tools and gets a token when it starts, and exits with the error if either fails. It never falls back to direct. It warns when `AGENT_DATABASE_URL` is unset, because the memory Lambda then finds nothing.
3. **Tokens:** a Cognito client-credentials token per attempt, requested with `aws_client_metadata` holding the claim's `claim_id` and `customer_id`. Held in memory, renewed near expiry or on resume, never checkpointed.
4. **Calls:** MCP over streamable HTTP with `langchain-mcp-adapters`, from the synchronous agent without taking the main thread's event loop. `name()` gives `<target>___<operation>`. The model's tools and `pay_claim` go through the Gateway. `start_claim`, `fail_claim`, `record_step`, `record_model_call`, the run routes and the memory save stay direct with the agent key.
5. **Answers:**
   - a result with `isError` (an app 4xx, or the Gateway's own validation) reaches the model as a tool message, word for word;
   - a JSON-RPC error `-32002` is a Gateway policy denial: the model gets "Refused by the Gateway: …" and it's recorded as a refusal step labelled as the Gateway's;
   - a 401 or 403 from the Gateway gets one fresh token and a retry; a second failure, or a lost connection, fails the attempt through `fail_claim`.
6. **Same tools on both routes:** the model sees the same tool names, descriptions and inputs as on the direct route. Only the step and span names show the route.
7. The worker's `traceparent` carries through the Gateway to the app's trace.
8. **`insureco env pull`** adds `GATEWAY_URL`, `COGNITO_CLIENT_ID`, `COGNITO_CLIENT_SECRET` and `COGNITO_TOKEN_URL`; `env clear` removes them.

Done when: tests with a stand-in Gateway (an in-process MCP server that names tools `<target>___<operation>`, returns `isError` results and raises `-32002`) cover every answer above, token renewal and retry, failing at start, and the route sent on `runs/next`.

## Live check

With the user's go-ahead: deploy `insureco-dev-app`, put the OpenAI key in its secret, `insureco env pull --env dev`, and start the worker with `GATEWAY_URL` set. `insureco work <the oldest waiting claim>` records a complete Decision through the Gateway: its steps show `app___…` names, its payment went through the Gateway, and the Gateway's spans and its LOG_ONLY decisions are in CloudWatch. Report what it spent.

## Not in this slice

Writing the real Cedar policy and switching to ENFORCE (a later effort, with AWS Greenlight). Phase 3's AgentCore Runtime.

## Undercover reference

At `week3day3-end`: `agent/gateway.py` (the route, and `GatewayRefused`), `agent/mcp_tools.py` (calling async MCP tools from the synchronous agent), `agent/routes.py`. Ours departs where this brief says: a Cognito token per attempt instead of SigV4, Lambda targets instead of an MCP server behind a Function URL, and memory as a Gateway target.

Background: [What can AgentCore Gateway do for identity and policy?](https://github.com/stevejgoodman/claims-agent/issues/9), [How does identity flow through the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/11), [What policies does the Gateway enforce, and how are refusals handled?](https://github.com/stevejgoodman/claims-agent/issues/12), [What does the Gateway pass back from an OpenAPI target?](https://github.com/stevejgoodman/claims-agent/issues/20), [How are the context-layer and memory Lambdas packaged and deployed?](https://github.com/stevejgoodman/claims-agent/issues/27), [Which route does each kind of run take, and how is it chosen?](https://github.com/stevejgoodman/claims-agent/issues/28).
