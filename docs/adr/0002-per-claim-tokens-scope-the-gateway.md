# The agent mints a per-claim token to scope its Gateway calls

For each attempt, the harness requests a Cognito client-credentials token carrying the claim's `claim_id` and `customer_id` (via `aws_client_metadata` and a V3_0 pre-token-generation trigger). The Gateway's Cedar policy permits a tool call only when the call's ids match the token's tags. We chose this over a REQUEST interceptor that looks the claim up in our database (a Lambda with database access, using the gateway's only request-interceptor slot) and over temporal session policies (client-supplied session ids of uncertain trust outside AgentCore Runtime, reset on every policy change).

The agent process mints its own scope, so this fences the *model* straying onto another claim or customer, the threat INTENT names, not a compromised agent host. The app stays the fence that counts on both routes: every agent operation is keyed by claim, the app derives policy and customer from the claim rather than accepting them, and it refuses any claim without an open attempt.

## Consequences

- Tokens are per attempt, held in memory only, renewed near expiry or on resume, never checkpointed.
- Memory search has no app-side check (the memory Lambda can't see attempts), so it is scoped only by the token's `customer_id` in Gateway mode and by the harness in direct mode. Accepted because the model never supplies `customer_id`.
- Infrastructure includes a pre-token-generation Lambda on the agent's Cognito client.

Decided in [How does identity flow through the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/11).
