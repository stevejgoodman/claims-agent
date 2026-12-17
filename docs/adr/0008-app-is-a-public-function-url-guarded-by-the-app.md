# The app is a public Lambda Function URL, guarded only by the app

The Gateway, the local agent worker and handlers' browsers all reach the app over the internet, so something has to face the public. In Phase 2 the app runs as one Lambda behind a Function URL with auth type `NONE`, as in undercover. It serves the handler pages, `/api` and `/agent` from one origin. The app's own guards are the only gate: the agent API keys on `/agent` (checked in memory against Secrets Manager values), the handler's session cookie on `/api`, and nothing on `/health` or the page files. Anyone who knows the URL can call it.

We rejected:
- **CloudFront and WAF in front of a Function URL with IAM auth.** Only CloudFront could call the function, and WAF would add a per-IP rate limit. It costs about $6–8 a month even when idle, adds a distribution to the stack, and moves the allowed origin to the CloudFront address. That's not worth it for a demo with made-up data and no real payments.
- **API Gateway HTTP API with throttling.** Its limits are per route, not per IP, so a flood would still lock out our own callers. It departs from undercover for little gain.
- **IAM auth on the Function URL alone.** Browsers can't sign requests, and the Gateway reaches an OpenAPI target with an API key, not SigV4. (Since ADR 0011, the Gateway reaches the app through a Lambda that sends the key, so only the browsers' reason stands.)

## Consequences

Accepted risks for Phase 2:
- **Cost:** every request, even a refused one, is a billed Lambda call.
- **Denial of service:** reserved concurrency is capped at 10, to bound Aurora connections and the bill. A flood can use up those 10 copies and throttle the worker and handlers.
- **Waking Aurora:** sign-in attempts reach the database, so strangers can keep Aurora from pausing.
- **Password guessing:** spread across many emails, guesses get around the 5-failure lockout per email.

Other consequences:
- `/docs`, `/redoc` and the full `/openapi.json` are off when deployed. The Gateway's OpenAPI file was served only under `/agent`, behind the agent key, until ADR 0011 removed it.
- Before any real customer data goes in, put CloudFront, WAF and origin access control in front. The app doesn't change; only the allowed origin setting and the stack do.

Decided in [How is the FastAPI app hosted so the Gateway, the worker and browsers reach it?](https://github.com/stevejgoodman/claims-agent/issues/24).
