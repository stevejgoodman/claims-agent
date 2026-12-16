---
type: security workflow
title: Handler Authentication, Authorization, and Sign-off
description: How handlers sign in, receive and lose sessions, and pass same-origin and role checks before protected API actions. Explains why agent API keys are separate from handler sessions and how authorized handlers sign off over-limit payments or change settings.
tags: [authentication, authorization, sessions, handlers, payments, security]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-e12b9e1760b230760b0127b4
    resource: repo://src/backend/agent_key.py
  - id: openwiki-source-5c607ab98f93d5404c6fd514
    resource: repo://src/backend/agent_routes.py
  - id: openwiki-source-8fe6286cbf87622b5f2eb4df
    resource: repo://src/backend/api_models.py
  - id: openwiki-source-afa6f4007819c229afe6c9c6
    resource: repo://src/backend/api_routes.py
  - id: openwiki-source-cba3bffb6e2ef1d0916c05b9
    resource: repo://src/backend/database.py
  - id: openwiki-source-eee138829c083c46978ac251
    resource: repo://src/backend/decisions.py
  - id: openwiki-source-f66f01f968415b26770607bc
    resource: repo://src/backend/environment.py
  - id: openwiki-source-b8ab8a354fa2c7a5b3547415
    resource: repo://src/backend/handler_guard.py
  - id: openwiki-source-903d93c317853d138a3b4c4f
    resource: repo://src/backend/passwords.py
  - id: openwiki-source-e8de2674051968d2206615b2
    resource: repo://src/backend/sessions.py
  - id: openwiki-source-2d6e0a259f9bf4f31df86b0e
    resource: repo://src/backend/settings.py
  - id: openwiki-source-c03da59bd160340b26812faa
    resource: repo://src/backend/sign_in.py
  - id: openwiki-source-e9c2ccbe807d289f9536c380
    resource: repo://tests/backend/test_guards.py
  - id: openwiki-source-595010c988273af486d68eea
    resource: repo://tests/backend/test_handler_actions.py
  - id: openwiki-source-3a46b5010f26fffb100bf576
    resource: repo://tests/backend/test_sign_in.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Handler Authentication, Authorization, and Sign-off

The application has two deliberately separate identities. The claim agent calls `/agent` with an `X-API-Key`; handler pages call `/api` with a browser session cookie. An agent key never substitutes for a handler session, so agent automation cannot use handler-only actions such as signing off an over-limit payment or changing the approval limit. The broader ownership boundary is described in [Backend system of record](../architecture/backend-system-of-record.md).

## Sign-in and request authorization

A handler signs in at `POST /api/sign-in` with an email and password. The email is trimmed and lower-cased before lookup. Passwords are verified with Argon2id using `argon2-cffi`; new passwords must be at least 12 characters. Unknown emails, missing passwords, wrong passwords, and locked accounts all receive the same `Email or password is wrong.` response. Unknown accounts and locked accounts are still checked against a dummy hash, avoiding an obvious timing distinction.

Five failures for one email within a 15-minute window lock that email for 15 minutes. Attempts made while locked are not counted. On PostgreSQL, sign-ins for one email take a transaction advisory lock so concurrent attempts cannot all pass the failure check; SQLite relies on its single-writer behavior and may report a database-lock failure under contention. A successful sign-in clears that email's failure records and rehashes an older-parameter password hash when needed.

On success, the server creates a 32-byte URL-safe random token, stores only its SHA-256 hash in `sessions`, and sends the token in the `session` cookie. The session is valid for 12 hours from creation and use does not extend it. The cookie is `HttpOnly`, `SameSite=lax`, and `Secure` everywhere except `localhost` and `127.0.0.1`. Signing out deletes the stored session and clears the cookie. Opening a new session also removes expired sessions.

```mermaid
sequenceDiagram
    participant Browser as Handler browser
    participant API as /api
    participant DB as Database
    participant Guard as Handler guards
    participant Payment as Payment logic

    Browser->>API: POST /api/sign-in with email and password
    API->>DB: Normalize email and check lockout
    API->>API: Verify Argon2id hash or dummy hash
    alt Credentials accepted
        API->>DB: Store SHA-256 token hash and 12-hour expiry
        API-->>Browser: Handler and session cookie
    else Credentials rejected
        API->>DB: Record failure unless already locked
        API-->>Browser: 401 with generic error
    end
    Browser->>API: Protected request with session cookie
    API->>Guard: Check Origin on unsafe method
    Guard->>DB: Resolve unexpired session to handler
    Guard->>Guard: Check can_sign_off_over_limit for privileged action
    alt Authorized sign-off
        Guard->>Payment: Sign off held payment with handler id
        Payment->>DB: Mark paid and record signer and time
        Payment-->>Browser: Paid payment
    else Missing or insufficient authorization
        Guard-->>Browser: 401 or 403
    end
```

*This sequence shows credential verification, session creation, and the authorization gates before a sign-off can change payment state.*

## The two guard planes

`/api/health`, `/api/sign-in`, and `/api/sign-out` are the only handler-facing routes outside the signed-in session guard. All other `/api` routes are mounted with both `same_origin` and `signed_in_handler` dependencies. The session guard hashes the presented cookie token, joins it to a handler, rejects absent, unknown, or expired sessions with 401, and does not expose the password hash. Read operations therefore require a handler session too, but not the elevated sign-off capability.

Unsafe methods (`POST`, `PUT`, `PATCH`, and `DELETE`) also require an allowed `Origin`. Locally, the origin must be listed in comma-separated `APP_ORIGINS`; if it is unset, none is allowed. In a deployed environment, the origin must be exactly `https://` plus the request `Host`. Safe reads do not require an Origin header. A failed origin check returns 403 before the action runs, providing same-origin protection in place of CSRF tokens.

The `/agent` router is separate and has only the `the_agent` dependency. `X-API-Key` is compared in constant time against `AGENT_DIRECT_KEY` and `AGENT_GATEWAY_KEY`, read from the environment on each request. Either valid key identifies an agent route (direct or Gateway); an absent, empty, or invalid key receives 401. The agent router never supplies `signed_in_handler`, and the `/api` router never accepts the agent key as a session. This separation is an invariant, not a convention: route-coverage tests reject routes that are unguarded, guarded by both identities, or missing the Origin check.

## Elevated handler authorization

Every signed-in handler has a persisted `can_sign_off_over_limit` capability alongside their role and password hash. The `over_limit_handler` dependency first resolves the session, then checks that capability. A handler without it receives 403 with the current approval limit, requested action, and handler name; the protected operation is not called. The capability is intentionally narrower than merely being signed in.

Only an authorized handler can:

- `POST /api/claims/{claim_id}/sign-off` — sign off a held payment;
- `PUT /api/settings/approval-limit` — change the approval limit and append an audit record naming the handler and time.

The agent can calculate payouts and request payment, but payment logic marks amounts above the current approval limit as `HELD`; it does not bypass the handler decision. A successful sign-off atomically changes only a real claim's held payment to `PAID`, records `signed_off_by`, `signed_off_at`, and `paid_at`, and returns the payment. Evaluation copies cannot be signed off, non-held or missing payments return a conflict, and repeated sign-off does not pay twice. See [Claims, decisions, and payments](../concepts/claims-decisions-and-payments.md) for the payment lifecycle.

Changing the approval limit is validated as a positive amount, takes effect for subsequent payout decisions, and appends rather than overwrites the settings history. An unauthorized handler may still read `/api/settings`, but cannot change it. Operational origin configuration and deployed behavior are covered in [Local and deployed operation](../operations/local-and-deployed.md); the Gateway/API-key boundary is covered in [Gateway and AWS](../integrations/gateway-and-aws.md).

## Failure and change checklist

When changing authentication or a protected action, preserve these invariants:

1. Keep `/api` and `/agent` on exactly one identity plane; never add an agent key as a fallback for handler authorization.
2. Keep the Origin dependency on every `/api` route, including newly added unsafe endpoints.
3. Resolve and validate the session on every protected request; never trust handler identity from request JSON.
4. Put the elevated capability check before sign-off or settings mutation, and pass the resolved handler ID to the domain operation for auditability.
5. Preserve generic sign-in failures, dummy-hash verification, lockout timing, hashed-at-rest session tokens, and fixed session expiry.

Focused tests in `tests/backend/test_sign_in.py`, `tests/backend/test_guards.py`, and `tests/backend/test_handler_actions.py` cover these boundaries: cookie and expiry behavior, lockout and password rehashing, route guard completeness, origin enforcement, agent-key rejection on handler routes, authorized payment transitions, refusal of evaluation copies and repeat sign-offs, and role refusal for both sign-off and settings changes.
