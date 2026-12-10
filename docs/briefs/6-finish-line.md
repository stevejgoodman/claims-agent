# Brief 6: The finish line

Read first: [the briefs' README](README.md), and every earlier brief (all built).

## Where we're heading

Phase 2 is switched over when the deployed stack passes the six checks below. This slice builds nothing new: it runs the checks, fixes what they find, and brings the docs up to date. A fix gets its tests and review like any other change.

## The checks

Run them on the deployed `dev` stack after one `insureco reset --confirm dev` and `insureco seed --env dev`, with the worker on the real models. Ask the user before starting: they cost money.

1. **One named claim through the Gateway:** `insureco work <the oldest waiting claim>` with `GATEWAY_URL` set records a complete Decision, with its steps on the claim page.
2. **A full set A dispatch at N=25 through the Gateway**, started from the queue page, works every waiting claim. Each ends decided, waiting for sign-off, or left for a handler with its reason, and the dispatch's summary matches its claims.
3. **The routes agree:** a tiny set A evaluation on the Gateway route and another on the direct route (restart the worker between them with and without `GATEWAY_URL`). Their `right` counts differ by at most one claim, and for every claim decided differently, compare its two traces: a difference caused by the route (a tool name, error text or a refusal) fails this check.
4. **The switch-over gate:** a set B evaluation through the Gateway, with no memory, scores `right` ≥ **0.52**. Phase 1's three set B runs (`data/evals/results/set_b/`) scored 0.54, 0.58 and 0.56; the gate is the lowest less their ±0.02 spread.
5. **A held payout:** an approval over $1,000 is held, shows as waiting for sign-off, and a handler who can sign off over the limit pays it from the claim page. Its Payment records who and when.
6. **The Gateway's LOG_ONLY decisions** show in CloudWatch, on the Gateway's `AuthorizeAction` spans with Transaction Search on.

## The docs

`docs/STATUS.md`, `docs/TECH-STACK.md`, `data/README.md` and `CLAUDE.md` describe Phase 2 as built: what runs where, how to run it locally and deployed, and the commands.

## Done when

All six checks pass, and the report gives each check's result, what the runs spent (from the app's records and the OpenRouter key's usage), and every fix made.

## Not in this slice

Phase 3. The real Cedar policy and ENFORCE. Hardening the public URL and Aurora's network access. Alembic.

Background: [In what order does Phase 2 get built and switched on?](https://github.com/stevejgoodman/claims-agent/issues/29).
