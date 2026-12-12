# Plan: Brief 5, the Gateway route

Branch: `phase2-5-gateway-route`, from `main` at `ffa813c` (4b merged in #48). Phase 1 also marks 4b as merged in `docs/STATUS.md`, which still says "awaiting merge". Nothing in the build creates, changes or deletes AWS resources until phase 6, and I ask before that and before any `git push`. Tests never use AWS, a model, the Gateway, OpenAI, a network or `.env`.

## Context

With `GATEWAY_URL` set, the claim agent's tool calls and its payment go through an AgentCore Gateway with three targets (the app, the context layer, memory), behind a Cognito token per attempt (ADR 0002), with a permit-all Policy in LOG_ONLY. Everything is added to `insureco-dev-app` (ADR 0010). Without `GATEWAY_URL` the worker stays on the direct route, unchanged.

## What's already built

- **The `Route` protocol** (`agent/routes.py`) with `call` and `name`, and every model tool, the security check, the referral and `pay` already go through `context.route`. Steps already take their names from `route.name`. The Gateway route slots in behind it.
- **The app's side:** it accepts `AGENT_GATEWAY_KEY` (`backend/agent_key.py`), takes the route on `runs/next` and records it on the run, and builds the Gateway's OpenAPI file for the six operations (`backend/gateway_openapi.py`) at any server URL.
- **The gateway key secret** `insureco-dev/agent-key/gateway` (4b).
- **The context lookups are typed with pydantic** (`context_layer/files.py`), and memory's shared settings and search are in `memory_store/`.
- **The installed `aws-cdk-lib`** has L2s for `Gateway` (with `exception_level` and `policy_engine_configuration`), `GatewayAuthorizer.using_cognito`, `LambdaTargetConfiguration`, `InlineToolSchema`, `InlineApiSchema`, `ApiKeyCredentialProvider`, `PolicyEngine` (`LOG_ONLY`) and `Policy` (`IGNORE_ALL_FINDINGS`). The gaps are the Gateway's log and trace delivery (L1 `logs.CfnDelivery*`) and the empty OpenAI secret (L1 `CfnSecret`, as 4a did).

## Questions for you before I build

1. **A payment the Gateway refuses.** INTENT and ADR 0003 say a refused payment waits for sign-off, but the app has no way to hold a *pending* Payment: `pay_claim` is the only thing that moves it, and undercover's `hold_payment` operation doesn't exist here. In LOG_ONLY the Gateway never refuses, so it can't happen in this slice. My plan: on `-32002` from `pay_claim`, the harness records a refusal step labelled as the Gateway's and leaves the Payment pending, with the claim keeping its Decision. The hold path comes with ENFORCE. Tell me if you want a `hold_payment` harness operation added now instead.

## Things I found that you should know first

1. **The new functions can't reserve concurrency in this account.** Its Lambda limit is 10 (4b's live check), so reserving 5 + 5 is impossible, as the app's 10 was. `-c reservedConcurrency=off` turns off all three functions' reservations. Synth without it still sets 10, 5 and 5, and the template test asserts those.
2. **The Gateway's role reads AgentCore Identity's secrets, not just the key's copy (a deviation from brief 5 Step 3.5, accepted by the user).** An `ApiKeyCredentialProvider` copies the key into a secret AgentCore Identity owns, and the stack gives the provider our key through a dynamic reference. The L2 grants the role `secretsmanager:GetSecretValue` on `bedrock-agentcore-identity!*` whatever form the provider is passed in. Phase 3 narrowed it with a Deny on every other secret, using CloudFormation's `ApiKeySecretArn.SecretArn`, but the phase 6 deploy failed: CloudFormation refuses that nested attribute ("must be a readonly property in schema"), and the stack rolled back. The user chose to take the Deny out and accept the prefix grant. In this account AgentCore Identity's vault holds only the gateway key's copy. The test asserts the role reads nothing under `insureco-dev/*`.
3. **The Gateway's tool schemas can't carry enums or string constraints.** Its `SchemaDefinition` has only `type`, `description`, `items`, `properties` and `required`. The generator turns a `Literal` into a string whose description lists the allowed values, and drops `minLength`. The model never sees these schemas, because it sees the local wrappers. Each Lambda handler validates its inputs against the real signature with pydantic, so a bad value gets the same refusal on both routes.
4. **A lost connection must fail the attempt, but `httpx.TransportError` is transient today.** On the direct route a dropped connection to the app waits and carries on. The brief says a lost Gateway connection fails the attempt through `fail_claim`. So the Gateway route turns transport errors, including anyio's exception groups, into `GatewayFailed`, which isn't in `TRANSIENT`.
5. **App errors keep working on the Gateway route.** The Gateway sends an app 4xx as `isError` with "Client error: API request failed with status: 422 - {…}". The route reads the status out of that prefix and raises the same `AppError` the direct route does, with the whole text as its detail, so the model reads it word for word as the brief says. A 403 is then still a refusal labelled as the app's, and a 409 "isn't running" still stops the claim with its run. An `isError` with no status, such as the Gateway's own validation or a Lambda's refusal, reaches the model word for word as a plain tool error.
6. **The error text differs between routes, as brief 5 requires.** Brief 6's check 3 fails a route-caused difference in error text. I follow brief 5's word-for-word rule here and flag it, so brief 6 compares claims with that in mind.
7. **The setup race from 4b.** STATUS says the worker and `insureco work`, started together on an empty schema, both run LangGraph's `setup()`, and one fails on a migration key. I fix it in `agent.persistence` by taking a Postgres advisory lock around both `setup()` calls. It's a few lines, and the memory Lambda never runs `setup()`. Found while building: a process waiting in `pg_advisory_lock` holds a statement open, and the saver's `CREATE INDEX CONCURRENTLY` waits for every open statement, so the two deadlock. The lock is taken with `pg_try_advisory_lock`, tried every 0.2 s. The test caught the race without the lock, and the deadlock with a waiting lock, against a throwaway pgvector container.

8. **A `-32002` on the harness's own Gateway calls** (the security check's `get_claim` and the referral's `record_decision`) fails the attempt with the Gateway's words, with no refusal step. It can't happen in LOG_ONLY; the effort that switches to ENFORCE should decide how they're handled.

## Choices the brief leaves open

1. **The MCP calls use `langchain-mcp-adapters`' `create_session`, not its LangChain tools.** Adapter tools fix their connection, and so their token, when they're listed, and they turn `isError` into an exception whose text we'd have to parse back. A session made per call with the attempt's `Authorization` header gives us the raw `CallToolResult` (`isError`, content) and the raw `McpError` (`-32002`). Each call runs on its own event loop (undercover's `run_async`), so the claim agents' threads never take the main thread's loop. The tools are listed once at start, with `session.list_tools` over the same `create_session`. Each call opens its own session, so each pays an `initialize` round trip; the live check reports the latency.
2. **The route is made per attempt.** `Harness.context_for` asks the route for the claim (`route.for_claim(claim_id, customer_id)`). `Direct` returns itself, and the Gateway returns a route holding that attempt's token. A resume calls `context_for` again, so it gets a fresh token, as ADR 0002 says. Tokens live only in that object, never in state, so they're never checkpointed.
3. **Token renewal:** a token is renewed when it has under 5 minutes left, and once on a 401 or 403 from the Gateway. A second 401 or 403 raises `GatewayFailed`.
4. **The start-up check** lists the Gateway's tools and requires all 14 names (the 13 model tools plus `app___pay_claim`), and gets one token with no claim metadata. The pre-token trigger copies the ids only when they're there. Any failure exits with the error and never falls back to direct.
5. **`traceparent` is injected explicitly** into each MCP request's headers from the current span (`opentelemetry.propagate.inject`), rather than left to ADOT's httpx instrumentation, so a test can check it. The app's function gets X-Ray active tracing, so the Gateway's call to the Function URL joins the same trace.
6. **Span names show the route** through the `insureco.operation` attribute, which becomes `route.name(...)` (`app___get_claim`), and spans and steps for a Gateway refusal carry `source=gateway`. The model's tool names, descriptions and inputs are the same objects on both routes.
7. **Cognito's domain suffix** is the first 8 characters of the stack's own UUID (from `AWS::StackId`), so it's unique per account without committing the account id.
8. **The client secret reaches `.env` through Cognito's `DescribeUserPoolClient`**, called by `env pull`, rather than a stack output (which would put it in CloudFormation in plain text) or a secret filled by a custom resource. The stack outputs `GatewayUrl`, `CognitoUserPoolId`, `CognitoClientId` and `CognitoTokenUrl`, each name in `insureco/names.py`. `insureco/deployed.py` gains the Cognito read.
9. **The pre-token trigger is `infra/pre_token.py`**, a plain module that the stack loads as inline code (`Code.from_inline(path.read_text())`), so the test imports the same file that's deployed.
10. **The memory Lambda doesn't need SQLite.** `memory_store/store.py` imports `SqliteStore` only inside `open_store`, so `search` loads on Lambda without `langgraph-checkpoint-sqlite`. The `memory` group becomes the brief's three packages plus `boto3` (for its secrets), and the SQLite packages stay in the project's own dependencies, where the worker gets them.
11. **The three zips come from one bundler.** `infra/app_bundle.py` becomes `infra/bundle.py`, with a `Bundle(group, copied, build_dashboard)` for each of the app, the context Lambda and the memory Lambda. The size check and the no-Docker check are shared, and the context zip carries the seven `context/` files, so a content-only change ships with a deploy.
12. **The Policy's statement:** one `permit` on the Gateway as resource, for any action, when the principal's `client_id` tag is the agent's client. The inbound authorizer admits only that client too. The Cedar comment lists the four intended rules word for word from the brief. I'll check the exact Cedar entity names against the AgentCore docs while building phase 3.

## Design

### `src/`

| Module | What it's for | Depends on |
|---|---|---|
| `agent/settings.py` | Gains `GATEWAY_URL` and the three `COGNITO_*` names, with their readers | — |
| `agent/routes.py` | `Route` gains `kind` (`direct`/`gateway`, from `insureco.names`) and `for_claim`. `GatewayRefused` and `GatewayFailed` live here, beside `Target` | `insureco.names` |
| `agent/tokens.py` (new) | `Cognito`: client-credentials tokens from `COGNITO_TOKEN_URL`, with `aws_client_metadata`. `AttemptToken`: one attempt's token, renewed near expiry or on demand | `httpx`, `settings` |
| `agent/mcp_calls.py` (new) | `run_async`, listing the Gateway's tool names, and one tool call with headers that returns the raw result. It turns `-32002` into `GatewayRefused`, a 401/403 into `Unauthorized`, and a lost connection into `GatewayFailed` | `langchain-mcp-adapters`, `mcp` |
| `agent/gateway.py` (new) | `Gateway` (the URL, the tools listed at start, `Cognito`) and `GatewayRoute` (one attempt's token). Names calls `<target>___<operation>`, retries once with a fresh token, and parses an `isError` into `AppError` or a plain tool error. `gateway_from_environment()` does the start-up check | `mcp_calls`, `tokens`, `routes`, `app.AppError`, `opentelemetry` |
| `agent/tools.py` | `perform` handles `GatewayRefused` (a refusal step labelled as the Gateway's, and "Refused by the Gateway: …" to the model) and a plain tool error | `routes` |
| `agent/claim_graph.py` | `pay` records a Gateway refusal and leaves the Payment pending (question 1) | `routes` |
| `agent/harness.py` | `context_for` uses `route.for_claim` | — |
| `agent/worker.py`, `agent/cli.py` | The route is chosen once at start: `worker` and `work` build it, exit on failure, and warn when `AGENT_DATABASE_URL` is unset. `runs/next` sends `route.kind` | `gateway` |
| `agent/persistence.py` | An advisory lock around `setup()` (point 7) | — |
| `context_layer/tools.py` (new) | `TOOLS`: the seven lookups by name, the one list the Lambda and the schema generator both read | `files` |
| `context_layer/lambda_handler.py` (new) | Strips `context___`, validates the inputs against the lookup's signature, and returns its answer as JSON | `tools` |
| `memory_store/lambda_handler.py` (new) | `search_memory(customer_id, claim_id, query)`. Reads `MEMORY_DATABASE_URL` and the OpenAI key from their secrets at cold start, then opens one `verify-full` connection per invocation (30 s, one retry) and a `PostgresStore` with the shared index and no `setup()`. Missing tables give `[]` and a warning | `store`, `settings`, `insureco.connect`, `insureco.secret_store`, `insureco.names` |
| `insureco/names.py` | Gains the OpenAI key secret, the Gateway's, targets' and Cognito's names, and the four outputs | — |
| `insureco/deployed.py` | Gains `client_secret(pool_id, client_id)` from Cognito | `boto3` |
| `insureco/environments.py` | `env pull` adds `GATEWAY_URL` and the three `COGNITO_*`. `env clear` removes them | `deployed`, `agent.settings` |

The model's tools, the security check, the referral and `pay_claim` go through the route. `start_claim`, `fail_claim`, `record_step`, `record_model_call`, the run routes, `context_for`'s and `pick_up`'s reads of the claim, and the memory save stay on `App` and the store, direct with the agent key. The Lambdas import only `context_layer`, or `memory_store` with `insureco`'s `connect`, `secret_store` and `names`. A test imports each handler with `agent` and `backend` blocked.

### `infra/`

| File | What it's for | Depends on |
|---|---|---|
| `bundle.py` (renamed from `app_bundle.py`) | One local bundler for the three zips, with each zip's group and copied paths | — |
| `pre_token.py` (new) | The V3_0 pre-token trigger: copies `claim_id` and `customer_id` from `aws_client_metadata` into the access token's claims | — |
| `tool_schemas.py` (new) | `InlineToolSchema`s for the context and memory targets, from the functions' pydantic signatures, reduced to what `SchemaDefinition` takes | `context_layer.tools`, `memory_store.lambda_handler` |
| `gateway.py` (new) | A construct for Cognito, the two Lambdas, the OpenAI secret, the credential provider, the Gateway with its three targets, its log and trace delivery, and the Policy engine and Policy | `bundle`, `pre_token`, `tool_schemas`, `backend.gateway_openapi`, `insureco.names` |
| `app_stack.py` | Adds the Gateway construct, given the app's Function URL, and X-Ray tracing on the app's function | `gateway` |

The app target's OpenAPI file is built at synth by `gateway_openapi(make_app(), url)` with the Function URL as a token, serialised with `Stack.to_json_string` so CloudFormation fills in the URL, and inlined with schema validation off, since the URL isn't known at synth.

## Phases

After each phase a fresh subagent reviews the diff against `docs/CODING-STANDARDS.md` and the brief, as `docs/PROCESS.md` says. I fix what it would block the merge for, tick the boxes here, update `docs/STATUS.md` and commit.

### Phase 1: Cognito

`infra/pre_token.py`, and the user pool, domain, resource server, client and trigger in `infra/gateway.py`, added to the app stack with its outputs.

- [x] pytest: the trigger's handler, given a sample V3_0 client-credentials event with `aws_client_metadata`, returns both `claim_id` and `customer_id` under `claimsAndScopeOverrideDetails.accessTokenGeneration.claimsToAddOrOverride`. With no metadata it adds nothing and doesn't fail.
- [x] Template test: a user pool on the `ESSENTIALS` feature plan, a domain whose prefix starts `insureco-dev-`, one resource server, one client with only `client_credentials`, a secret, the one `insureco/agent` scope, no sign-in flow but the refresh Cognito requires (`ALLOW_REFRESH_TOKEN_AUTH`), and a 60-minute access token. The trigger is attached as `PreTokenGenerationConfig` with `LambdaVersion: V3_0`, and the trigger's code is the text of `infra/pre_token.py`.
- [x] `cdk synth --strict` and `make check` are green.

### Phase 2: The context and memory Lambdas

`context_layer/tools.py`, both `lambda_handler.py`s, `tests/gateway_context.py`, the bundler refactor, `infra/tool_schemas.py`, the two functions and the OpenAI secret. The `aurora` pytest marker, left out of the default run.

- [x] pytest: the context handler, with a fake Gateway context, answers each of the seven lookups by `context___<name>`, with the same answer and `sources` as `files`. An unknown tool and a bad input such as `document="nope"` are refused in a plain sentence. (On both routes the model's own tool wrappers check its inputs first, so this check is the Lambda's backstop.)
- [x] pytest: the memory handler, called as the Gateway calls it, over `SqliteStore` with fake embeddings in place of Aurora, finds a customer's earlier claim, never another customer's, and leaves out the current claim. Missing tables give `[]` and log a warning. Secrets are read once over two invocations, through a fake `Secrets`. The handlers import with `agent` and `backend` blocked.
- [x] pytest `-m aurora` (skipped when `MEMORY_DATABASE_URL` is unset): a search of the deployed store answers. It is run in phase 6.
- [x] pytest: the tool schemas list the seven context tools and `search_memory`, with each one's properties, types and required list from its signature, and each `Literal`'s values in its description.
- [x] pytest: the bundler's copy step gives each zip exactly its layout (the context zip has the seven `context/` files, and the memory zip has the CA bundle), and both still fail without `npm`/`uv`. Once by hand, a real bundle of each zip: the context zip is 9 MB and the memory zip 110 MB unzipped, and `psycopg_binary` and `pydantic_core` are the `aarch64` builds.
- [x] Template test: both functions are python3.12, arm64, with X-Ray `Active` (512 MB/30 s/5 and 1024 MB/60 s/5). The context function has no environment and no secret grants. The memory function reads only `insureco-dev/database/insureco_memory-*` and the OpenAI secret, which is a `CfnSecret` with no value.
- [x] `make check` is green.

### Phase 3: The Gateway

The credential provider, the Gateway, its three targets, the log and trace delivery, the Policy engine and Policy, and X-Ray on the app's function.

- [x] Template test: the Gateway has a `CUSTOM_JWT` authorizer on the pool's discovery URL that allows only the agent's client, `ExceptionLevel: DEBUG`, MCP with no semantic search, and the Policy engine in `LOG_ONLY`.
- [x] The same test: three targets named `app`, `context` and `memory`. `app` is OpenAPI with the six operations and the Function URL as its server, and an API-key credential in the `X-API-Key` header. `context` and `memory` are Lambda targets on the two functions.
- [x] The same test: the Gateway role may invoke only the two functions and read only AgentCore Identity's secrets (point 2), with nothing on `insureco-dev/*`. The app target sends the key with no `Bearer ` prefix. A Gateway log group is kept 7 days, and the Gateway's traces are delivered to X-Ray.
- [x] The same test: one Policy with `ValidationMode: IGNORE_ALL_FINDINGS`, whose statement permits on the Gateway and holds the four intended rules in a comment.
- [x] `cdk synth --strict` lists the three stacks, the data and account stacks' templates are unchanged, and `make check` is green.

### Phase 4: The Gateway route in the worker

`agent/tokens.py`, `mcp_calls.py`, `gateway.py`, and the changes to `routes`, `tools`, `claim_graph`, `harness`, `worker`, `cli`, `settings` and `persistence`. The `langchain-mcp-adapters` and `mcp` dependencies. The stand-in Gateway (`tests/agent/stand_in_gateway.py`) is a small MCP server answering JSON-RPC by hand, served in-process through `httpx.ASGITransport`. Found while building: FastMCP turns a tool's exception into an `isError` result, so it can't answer the Policy's `-32002`. It names tools `<target>___<operation>`, forwards `app___…` to the in-process app with the gateway key, and calls `context` and `memory` in-process. It can be made to return `isError`, raise `-32002`, answer 401, or drop the connection. A stand-in Cognito token endpoint runs on `httpx.MockTransport`.

- [x] pytest: a claim worked on the Gateway route with a stub model records a complete approval, with the Payment paid through `app___pay_claim`, and every step line is named `app___…`, `context___…` or `memory___…`. A decline and a held approval work too.
- [x] pytest: an app 422 reaches the model as the Gateway's `isError` text, word for word. An app 403 is a refusal labelled as the app's. A Gateway validation `isError` reaches the model word for word. A `-32002` reaches the model as "Refused by the Gateway: …" and is recorded as a refusal labelled as the Gateway's. A `-32002` on `pay_claim` records the refusal and leaves the Payment pending (question 1).
- [x] pytest: a 401 gets one fresh token and a retry that succeeds. A second 401 fails the attempt through `fail_claim`, and so does a dropped connection. A token near expiry is renewed before the call, and a resumed attempt gets a fresh one. No token is in the checkpoint's state.
- [x] pytest: each token request carries `aws_client_metadata` with the claim's `claim_id` and `customer_id`. Each MCP request carries the attempt's bearer token and a `traceparent` from the claim's trace.
- [x] pytest: with `GATEWAY_URL` set, the worker exits with the error when listing tools fails, when a tool is missing, or when no token comes back. It warns when `AGENT_DATABASE_URL` is unset. It sends `gateway` on `runs/next`, and `direct` without `GATEWAY_URL`.
- [x] pytest: the model is bound to the same tool names, descriptions and input schemas on both routes.
- [x] pytest (`TEST_POSTGRES_URL`, skipped otherwise): two `persistence()`s opened at once on an empty schema both set up without error.
- [x] `make check` is green.

### Phase 5: `env pull` and the docs

`insureco/deployed.py`, `environments.py`, `names.py`, then `infra/README.md` (the Gateway's pieces, the OpenAI secret to fill by hand, `reservedConcurrency=off`), `docs/STATUS.md` (brief 5 and how to work on each route), and the briefs' README's settings table if it differs from what was built.

- [x] pytest, with a fake `Secrets` and `Deployed`: `env pull --env dev` adds `GATEWAY_URL`, `COGNITO_CLIENT_ID`, `COGNITO_CLIENT_SECRET` and `COGNITO_TOKEN_URL` beside 4b's three, leaving other lines alone. `env clear` removes all seven and restores the local key. A missing output names it and leaves `.env` untouched.
- [x] A reviewer subagent reads the docs against the code and finds no command or name that differs.
- [x] `make check` is green.

### Phase 6: Live check

Only with your go-ahead, and only the steps the brief lists. Every command uses `AWS_PROFILE=AIOps` in us-east-1.

- [x] I show you `cdk diff insureco-dev-app -c reservedConcurrency=off`, then deploy it.
- [x] You put the OpenAI key in `insureco-dev/openai-key` (so it never passes through me), and I check that the secret has a value without reading it.
- [x] `insureco env pull --env dev`. The worker starts with `GATEWAY_URL` set, lists the 14 tools and gets a token.
- [x] The `-m aurora` memory test passes against the deployed store.
- [x] `insureco work <the oldest waiting claim>` records a complete Decision through the Gateway. Its steps on the claim page show `app___…` names, and its Payment went through `app___pay_claim`.
- [x] In CloudWatch: the Gateway's spans for that attempt, with its LOG_ONLY policy decisions, joined to the worker's trace id.
- [x] `insureco env clear` takes `.env` back to local mode.
- [x] I report what it spent: the models' cost from the attempt's record, the Gateway's and Lambdas' calls, and the stack's added idle cost (one more secret at about $0.40 a month, with Cognito's Essentials plan, the Gateway and the Lambdas costing nothing while idle).

What the live check found and fixed (each with a test, then redeployed with the user's go-ahead):

- AgentCore refuses an empty MCP protocol configuration at deploy, though synth allows it. The Gateway names its supported versions (2025-11-25, 2025-06-18 and 2025-03-26); our `mcp` client negotiates 2025-11-25.
- LangGraph's `store.search` refreshes TTLs by default, which is an `UPDATE` the SELECT-only `insureco_memory` is refused. The memory search passes `refresh_ttl=False`.
- CDK reuses a bundle whose source and options match, and all three zips bundle from `src`, so the context and memory functions had been deployed with the app's zip. Each zip's name now goes in its bundling environment.
- The branch review raised two route differences to check before brief 6 and ENFORCE. An app 5xx fails the attempt on the direct route, but on the Gateway route it arrives as an `isError` whose text doesn't match `APP_STATUS` (only "Client error" does), so the model would read it as a tool error. And a Gateway JSON-RPC error other than `-32002`, such as `-32602` for bad inputs, fails the attempt; the route assumes the Gateway reports input validation as `isError`, which the live check didn't probe.
- Each Gateway call costs four round trips, not two: `initialize`, `notifications/initialized`, `tools/list` (the `mcp` client lists the tools to validate a result's output schema) and `tools/call`, about 1 s in all. Caching a session per attempt would cut that; not done here.

## Not in this slice

The real Cedar policy and ENFORCE, and with them the hold path for a refused payment (question 1). Phase 3's AgentCore Runtime.
