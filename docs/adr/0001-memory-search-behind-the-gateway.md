# Memory search goes through the Gateway as its own target

The claim agent's `search_memory` goes through the AgentCore Gateway like every other tool it calls, as a third Gateway target next to the app and the context layer. That target is a Lambda over LangGraph's Postgres store on Aurora, holding each customer's memories under that customer's own namespace. The reference design we follow ([undercover](https://github.com/ed-donner/undercover/blob/week3day3-end/agent/tools.py)) reads memory in-process instead. We departed from it because INTENT requires the Gateway's policy to see every call the model makes, and a memory search is one of those calls. Routing it through the Gateway puts the rule that one customer's memories serve only that customer's claims (claims manual section 11) under the same identity, policy and audit trail as the other tools.

## Consequences

- Saving to memory is not a model tool. The harness saves the claim and its decision after a recorded decision, writing straight to the store over `AGENT_DATABASE_URL` (as the checkpointer does) rather than through the Gateway; the memory Lambda serves search only. (Revised in [How does identity flow through the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/11).)
- Without the Gateway, the route calls a local SQLite store in-process, so the claim agent's tools are the same in both modes.
- Phase 3 may replace the store with AgentCore Memory. The Gateway target is where that swap would happen.
- The memory and context-layer targets are **Lambda targets**: the Gateway invokes each function directly with its own role. Undercover instead runs the context layer as an MCP server behind a Function URL with IAM auth. Our no-Gateway mode already calls the same code in-process, so an MCP server would exist only for the Gateway. With a Lambda target, there is no web server, function URL or request signing. The cost is that you can't point an MCP client straight at a function to debug it. (Decided in [How are the context-layer and memory Lambdas packaged and deployed?](https://github.com/stevejgoodman/claims-agent/issues/27).)

Decided in [Which tools and data go behind the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/10).
