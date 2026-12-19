# The Gateway's `app` target is a Lambda that sends each call on to the app

Brief 5 made the Gateway's `app` target an OpenAPI target. The Gateway called the app's Function URL itself, and sent the gateway agent key through an AgentCore Identity API-key provider. AWS Greenlight writes the Gateway's real policies, but it reads the tools of Lambda targets and MCP-server targets only. With an OpenAPI target, it could not see the six tools that the rules are about: `get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, `record_decision` and `pay_claim`.

So the `app` target is now a Lambda target, like `context` and `memory`. Its function, `src/app_target/lambda_handler.py`, takes the tool's name from the Gateway's client context and sends the call to the app's Function URL with the gateway agent key, which it reads from its secret. The tools keep their names (`app___get_claim` and so on) and their inputs. Their schemas are made at synth from the app's own routes. The app still checks the key, the claim's open attempt and the inputs, as before. An app 4xx or 5xx is raised with the same words the OpenAPI target used, so the worker reads its status as before.

Each call on the Gateway route also carries the header `x-amzn-bedrock-agentcore-policy-session-id`, which Greenlight and the Gateway policy group one attempt's calls by. Its value is one ID for each attempt, a UUID5 of the attempt's checkpoint thread, so a resumed attempt keeps it. The ID only groups calls. It gives no access: the claim and the customer still come from the attempt's token (ADR 0002), which rejected a session ID that the client supplies as the source of scope. A temporal Gateway policy that Greenlight writes later checks the order of the agent's own calls, inside the scope that the token sets.

We rejected:
- **The app's own Lambda as the target.** It would remove one hop, but the app would then trust the Gateway's IAM role in place of the agent key. That goes against ADR 0008, where the app is guarded only by the app, and against the rule that the agent sends its key on every request.
- **An MCP server on AgentCore Runtime as the target.** Greenlight can read it, but it needs a container image, a Runtime and the Gateway's OAuth to that Runtime, for the same six forwarded calls.
- **Keeping the OpenAPI target.** Greenlight would write no policy on a payout, a Decision or a Payment.

## Consequences

- Each app call on the Gateway route runs two Lambdas, the target and the app, and takes about 50 ms more. The target reserves the app's 10 copies. Where concurrency isn't reserved, as on the `AIOps` account, both count against the account's limit of 10.
- A Lambda target's number input has not yet been checked to be a Cedar decimal in a policy, as the OpenAPI target's was. The `pay_claim` amount rule depends on it, so the Greenlight run that writes it checks it.
- The Gateway's role reads no secret now. It invokes the three functions, and gets the Gateway's own workload identity token, which the Gateway gets on every tool call whatever the target. The app target's function reads only the gateway key.
- Through a Lambda target, the Gateway hands back the function's exception as Lambda's error JSON, with a stack trace. The worker keeps only its `errorMessage`, so the model sees the same words as on the direct route.
- AgentCore can't change a target from OpenAPI to Lambda in place, and the new target must keep the name `app`. An environment that still has the OpenAPI target is deployed twice: once without the `app` target, then with it.
- ADR 0008 gave the OpenAPI target's API key as one reason against IAM auth on the Function URL. The other reason, browsers, still holds.
- The placeholder policy names the caller (`principal == AgentCore::OAuthUser::"<client id>"`; the caller's id is the client id) and not the token's `client_id` tag. Greenlight replays the logged calls with the caller's id but without its tags, so with a tag test no policy allowed any replayed call, every call read as denied, and every policy that waits for an earlier call to succeed denied all the recorded calls.
- `GET /agent/openapi.json` is gone, since no target reads it. The app target's tool schemas are made at synth from the same document, built from the app's routes.
