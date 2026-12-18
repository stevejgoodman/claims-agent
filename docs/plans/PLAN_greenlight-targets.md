# Plan: a Gateway that AWS Greenlight can read

Branch: `phase2-greenlight-targets`, from `main`. No brief covers this slice. It comes from the first AWS Greenlight run on 17 Dec 2026 (run `0001-traces+author`, still open in `.greenlight/`). Phases 1 to 5 touch no AWS and spend nothing. Phase 6, the live check, deploys `insureco-dev-app` and works one claim with the real models, and I ask before it runs. I also ask before any `git push`.

## Context

Brief 5 left the Gateway's Policy as a placeholder in LOG_ONLY, "ready for the real rules a later effort writes, with AWS Greenlight". The first Greenlight run found two things that stop that effort:

1. **Greenlight can't read the `app` target.** It reads the tools of Lambda targets and MCP-server targets only. `app` is an OpenAPI target ([infra/gateway.py:269](../../infra/gateway.py#L269)), so Greenlight sees 8 of the Gateway's 14 tools: the 7 context lookups and `search_memory`. The 6 tools that the rules in the policy wording and the claims manual are about (`get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, `record_decision`, `pay_claim`) are not in its schema. It can't write or check a policy on a payout, a Decision or a Payment.
2. **No call carries a policy session ID.** Greenlight groups recorded calls by the `x-amzn-bedrock-agentcore-policy-session-id` header, one ID per task, and can't use a call without one. Of the 994 calls it read from the last 7 days, none had one. A rule that looks back at earlier calls, such as "pay only after an approval was recorded", needs it.

This slice makes `app` a Lambda target with the same six tools, the same names and the same inputs, and has the worker send a policy session ID for each attempt. The model, the app and the direct route don't change.

## Design

| Module | Change |
|---|---|
| `src/insureco/app_operations.py` (new) | The six operations' method and path by name, moved from `OPERATIONS` in [src/agent/app.py](../../src/agent/app.py#L19). One table that the worker's direct route and the new Lambda both read, so each path is written once. |
| `src/agent/app.py` | Imports the table. |
| `src/app_target/lambda_handler.py` (new) | The `app` target's function. It takes the tool's name from the Gateway's client context, as `insureco/lambda_target.py` does for the other two, fills the path from `claim_id`, sends the rest as the body, and sends the request to the app's Function URL with the gateway key in `X-API-Key`. It returns the app's JSON answer. When the app answers 4xx or 5xx, it raises with the same text the OpenAPI target gives today, `API request failed with status: <code> - <body>`, so `error_of` in [src/agent/gateway.py](../../src/agent/gateway.py#L48) reads the status as before. It reads the key from its secret and the app's URL from an environment variable, once per copy. |
| `infra/tool_schemas.py` | `app_schema()`: the six tools' input schemas, made at synth from the app's own request models through `gateway_openapi`, with `claim_id` and the body's fields at the top level, as the Gateway gives them now. A test checks that each tool's inputs are the same names the worker sends. |
| `infra/bundle.py` | A fourth zip, `app_target`, with the `app_target` group's wheels (`httpx`, `pydantic`, `boto3`) and the four `insureco` modules it imports. |
| `infra/gateway.py` | The `app` target becomes `add_lambda_target("App", gateway_target_name=APP_TARGET, …, tool_schema=app_schema())`. The OpenAPI target, the `ApiKeyCredentialProvider` and the `CredentialPrefix` override are removed, and so is the wildcard-secret acknowledgement, because nothing needs AgentCore Identity's secrets any more. `LambdaTargets` gains the function, which may read the gateway key's secret only. The Gateway's role may invoke the three functions. |
| `src/agent/gateway.py` | `policy_session_of(thread)`: a UUID5 of the attempt's checkpoint thread. A resumed attempt keeps its session, and a new attempt gets a new one. `trace_headers` adds `x-amzn-bedrock-agentcore-policy-session-id`. `GatewayRoute.for_claim` takes the attempt's thread and makes its session ID from it, and the start-up check uses one of its own. |
| `src/agent/routes.py`, `src/agent/harness.py` | `Route.for_claim` takes the attempt's thread as well, and the harness passes it. The direct route ignores it. |
| `docs/adr/0011-the-app-target-is-a-lambda.md` (new) | Why `app` stops being an OpenAPI target, and what the session ID is for. |
| `docs/TECH-STACK.md`, `docs/STATUS.md`, `infra/README.md` | The three Lambda targets, the session header, the new zip. |

### Choices this plan makes

- **A thin forwarding Lambda, not the app's own Lambda.** The app's function could also take Gateway invocations and run the route in-process. That would remove one HTTP hop, but the app would then trust the caller's IAM role in place of the agent key, which goes against ADR 0008 (the app is guarded only by the app) and INTENT's rule that the agent sends its key on every request. The forwarding Lambda keeps the app as it is: it still sees `X-API-Key`, and it still refuses any claim without an open attempt. The cost is one more small function and about 50 ms on each app call.
- **The session ID is a UUID5 of the attempt's checkpoint thread.** The header takes 1 to 128 letters, digits or hyphens, and the thread name has `/` and `:`. A UUID5 is stable for an attempt across resumes, which is what "one ID per task" asks for.
- **The session ID is for grouping, not for trust.** ADR 0002 rejected scoping calls by a session ID the client supplies, and that stays: the claim and customer still come from the token. ADR 0011 says so. A temporal policy that Greenlight proposes later is then a check on the agent's own order of calls, inside the scope the token sets.
- **Tool names and inputs stay the same.** The target stays `app`, so the tools stay `app___get_claim` and so on. The worker's `expected_tools()` check, the steps, the spans and the model's tools don't change.

## Phases

### Phase 1: one table of app operations
- [x] `OPERATIONS` lives in `src/insureco/app_operations.py`, and `src/agent/app.py` imports it.
- [x] `make check` passes, with no test changed except imports. (The review asked for `tests/insureco/test_app_operations.py`, which checks the table against the app's own routes and `request_of`'s bodies.)

### Phase 2: the policy session ID
- [x] `policy_session_of` gives the same ID for the same attempt and a different one for a new attempt; a test covers both, and one checks the ID matches `^[A-Za-z0-9-]{1,128}$`.
- [x] On the Gateway route, every request of an attempt carries the header with its ID. The stand-in Gateway in the tests records the headers, and a test checks a tool call and `pay_claim`.
- [x] The direct route sends no such header.
- [x] `make check` passes.

### Phase 3: the `app` target's function
- [x] Tests call `lambda_handler.handler` with a fake Gateway context (`tests/gateway_context.py`) and an `httpx.MockTransport` app, for each of the six tools: the method, the path, the body and `X-API-Key` are right, and the answer is the app's JSON.
- [x] An app 403, 409, 422 and 500 each raise with `API request failed with status: <code> - <body>`, and a test passes that text through `error_of` and gets the same `AppError` status as today.
- [x] An unknown tool and a missing `claim_id` are refused with a plain sentence.
- [x] `make check` passes, with coverage at 80% or more.
- [x] Review fixes: `request_of` URL-encodes `claim_id`, so it stays one path segment. The key header, the timeout, the 204 answer, and the failure text with the regex that reads it are in `insureco/app_operations.py`, which both callers use. The stand-in Gateway now runs the real `forward` for `app___…` tools.

### Phase 4: the infrastructure
- [x] `cdk synth --strict` passes, and `make check` passes.
- [x] A template test asserts: three Lambda targets named `app`, `context` and `memory`; no OpenAPI target; no `ApiKeyCredentialProvider`; the Gateway role may invoke exactly the three functions and read no secret; the `app` function may read only the gateway key's secret and has the Function URL in its environment; the policy engine is still LOG_ONLY.
- [x] A test checks that `app_schema()` lists the six tools, each with the input names the worker sends, and `claim_id` required on each.
- [x] Review fixes: the app target reserves the app's 10 copies (`APP_CONCURRENCY`, one constant for both), since every app call through the Gateway passes through it first. The status regex is no longer anchored to the start of the Gateway's text.

### Phase 5: docs
- [x] ADR 0011 written. TECH-STACK's "two routes" section, STATUS and `infra/README.md` describe the three Lambda targets and the header.
- [x] `make check` passes.

### Phase 6: live check (with your go-ahead)
- [x] `cdk diff insureco-dev-app` showed only the target change, the new function and its role, and the removed credential provider. I showed it to you before `cdk deploy insureco-dev-app`. The deploy failed and rolled back: AgentCore can't change a target from OpenAPI to Lambda in place, and the new target must keep the name `app`. With your OK, two deploys: one without the `app` target, then one with the Lambda target.
- [x] `insureco env pull --env dev`, then the worker starts on the Gateway route and lists the 14 tools.
- [x] `insureco work CLM-1001` recorded a complete Decision through the Gateway (approve, $420.00, 18 steps named `app___…` and `context___…`), and its Payment is paid. Dev's data was reset and seeded first, with your OK, since no claim was waiting.
- [x] An app refusal through the new target reaches the worker with its status: `app___get_claim` on a claim with no open attempt, sent by hand with a token, answers `isError` with Lambda's error JSON, and `status_of` reads 409 from it.
- [x] The Gateway's log group shows that claim's 18 calls with `clientSuppliedPolicySessionId` set, one ID for the attempt.
- [x] Greenlight's `agentcore.gateways list` shows `insureco-dev-gateway` with 14 tools, no unsupported target, and its policy engine.
- [x] Cost: the attempt's models cost $0.0017 (36,192 tokens in, 564 out). The Lambda, Gateway and log costs of a few dozen calls are under one cent.
- [x] Fixes the check found:
  - Every tool call failed with AccessDenied on `bedrock-agentcore:GetWorkloadAccessToken`. The Gateway gets its workload identity token on every call, whatever the target, and the construct granted it only with a credential provider. `AgentGateway.grant_workload_token` grants it on the Gateway's own workload identity only, and a template test checks it.
  - Through a Lambda target, the Gateway hands back an exception as Lambda's error JSON, with a stack trace, and the model saw it word for word. The worker keeps only `errorMessage` (`gateway.message_of`), and the stand-in Gateway now wraps errors as the real one does.

## Not in this slice

Writing or enforcing the Gateway's real policies (the Greenlight run that follows). The load of 25 claim agents at once. Phase 3's AgentCore Runtime.
