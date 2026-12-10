# Brief 3: The handler pages

Read first: [the briefs' README](README.md), [brief 1b](1b-handler-facing-app.md) (built; its `/api` router is what these pages read), [ADR 0007](../adr/0007-steps-a-handler-sees-are-app-records.md), [ADR 0008](../adr/0008-app-is-a-public-function-url-guarded-by-the-app.md).

## Where we're heading

InsureCo's claims handlers see the queue, the latest dispatch, the evaluations and each claim in full, with what the agent did on it step by step, and they sign off held Payments and change the approval limit. Every page needs a signed-in handler.

## Step 1: The app shell

1. A React, Vite and TypeScript single-page app in `dashboard/`. After `npm run build`, FastAPI serves `dashboard/dist` at `/`, from the same origin as `/api`, so the session cookie and the Origin check hold. The app's own routes are mounted before the pages.
2. In development, Vite proxies `/api` to the app on port 8000, and `APP_ORIGINS` includes Vite's origin. `make dev` starts Vite too.
3. Pages read JSON from `/api` only. A 401 sends the handler to sign-in. A 403 shows the app's message, which says what they can't do and why.
4. While a run is requested or running, the pages that show it poll every 2 s. Otherwise they don't poll. There are no server-sent events, because each open page would hold one of the app's pooled database connections.
5. `make check` gains the dashboard's checks: ESLint, Prettier, `tsc`, and vitest with 80% coverage.

## Step 2: The pages

- **Sign-in:** email and password.
- **Queue:** each claim with its place (waiting, in progress, waiting for sign-off, decided, left for a handler). Starting a dispatch with 1–25 claim agents. The current run as requested, running, finished or stopped, with its route. When the worker hasn't polled for 30 s: "Agent worker offline", when it was last seen, the command to start it (`insureco worker`), and the Start button disabled. When it's online, whether it works through the Gateway or direct.
- **Latest dispatch:** its claims and where each stands, its cost and time, and its summary when it finishes.
- **Scoreboard:** evaluations newest first with their measures and route, and starting an evaluation (set A, set B or the security set; tiny or whole; 1–25 claim agents). Each opens to its **evaluation** page: its claims beside the handlers' decisions, with the misses easy to spot.
- **Claim:**
  - its details, and the Decision record with the Calculation line by line;
  - sign-off for a held Payment, for a handler who can sign off over the limit;
  - the latest attempt's steps open, with refusals and held Payments standing out;
  - earlier attempts collapsed to one line each: how it ended and why, cost and time;
  - each attempt's `trace_id` in small print, for finding its trace in Omni;
  - the "Context used" panel: everything looked up, once each, grouped by file with each file's source.
  - An evaluation copy uses the same page, marked "copy of CLM-…" with a link to its evaluation, and no sign-off.
- **Settings:** the approval limit, with who changed it and when.

Done when: vitest covers each page's states (loading, empty, error, a 403's message, the offline worker), and `make check` is green.

## Live check

With `make dev` running on SQLite, after `insureco seed` with `HANDLER_SEED_PASSWORD` set and one claim worked by `insureco work` (or claims seeded into each state by a test fixture): sign in through the Playwright MCP server as a handler and check every page in turn, including a sign-off, a limit change, a refused action by a handler who can't sign off over the limit (added for the check with `set-password`), and the offline worker. Report what you saw.

## Not in this slice

Agent configuration versions, improvement rounds and their settings, a Stop button, rejecting a held payout. Branding beyond a plain, readable style.

## Undercover reference

At `week3day3-end`: `dashboard/src/` (pages, `api.ts`, `StepList.tsx`, `ContextUsed.tsx`, `DecisionPanel.tsx`), `backend/dashboard.py` (serving the build). Ours departs where this brief says: the app's own sign-in rather than Supabase Auth, the worker's state on the queue page, and the route shown on runs.

Background: [How are the handler pages built, and how do they show a claim's work live?](https://github.com/stevejgoodman/claims-agent/issues/18), [How exactly does handler sign-in work?](https://github.com/stevejgoodman/claims-agent/issues/17).
