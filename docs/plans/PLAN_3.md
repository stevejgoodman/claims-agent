# Plan: Brief 3, the handler pages

Branch: `phase2-3-handler-pages`, from `main` (not from `phase2-2-agent-worker`, which brief 2 is still building). Once approved, this file is saved as `docs/plans/PLAN_3.md`, as `docs/PROCESS.md` asks. Tests only, apart from the live check. Nothing calls a model, AWS or the network.

## Context

Brief 1b built the `/api` router the pages read: sign-in, the queue, the current run and worker state, the latest dispatch, the evaluations, the claim page, settings, dispatch and evaluation requests, sign-off and the approval-limit change. There is no UI yet. This slice adds the React, Vite and TypeScript app in `dashboard/`, has FastAPI serve its build at `/`, and adds the dashboard's checks to `make check`. It changes no `/api` shape.

## Questions settled before building

Brief 3 against the code and the ADRs leaves these open. Each has a recommendation, which this plan uses.

1. **Origin check on the built pages.** `same_origin` refuses a POST or PUT unless its Origin is in `APP_ORIGINS`. Under Vite the Origin is `http://localhost:5173`; served by FastAPI it is `http://localhost:8000`. The brief names only Vite's. **Recommendation:** `make dev` and the live check set `APP_ORIGINS=http://localhost:5173,http://localhost:8000`, and `STATUS.md` says so. No backend change.
2. **Types for `/api`.** Hand-written `src/types.ts` mirroring `api_models.py`, or generated from OpenAPI. **Recommendation:** hand-written, as undercover does. Generating needs a dump step and a freshness test for about 20 small models. Typed test fixtures make `tsc` catch a page that drifts from the types, though not types that drift from the app.
3. **Data fetching.** **Recommendation:** TanStack Query. Its `refetchInterval` accepts a function of the latest data, which is the brief's "poll every 2 s only while a run is requested or running" with no hand-rolled timers. Routing is `react-router-dom`. Styling is one plain CSS file.
4. **Test tooling.** vitest, jsdom, Testing Library, and a small `fetch` stub in `test/` that answers by URL and returns typed fixtures. No MSW, since the pages only use `fetch`.
5. **CI.** `make check` now needs Node, so `.github/workflows/check.yml` gains `actions/setup-node` and `npm ci`. Node 24 is installed locally.
6. **Playwright MCP.** The live check needs it, and this session doesn't have its tools loaded. The build session must have it enabled before phase 6. If it isn't, I stop and ask before substituting anything.

## Design

### Backend: serving the build

One new module, `src/backend/dashboard.py`, with `mount_dashboard(app)`, which `make_app()` calls last, after the `/agent` and `/api` routers, so the app's own routes win.

- When `dashboard/dist` exists, it mounts `dist/assets` as static files and adds a catch-all `GET /{path}` that returns the file if it exists in `dist`, else `index.html`. That lets a deep link such as `/claims/CLM-1001` load and reload.
- The catch-all refuses `api/…` and `agent/…` paths with a 404, so a mistyped API path never answers with HTML.
- When `dist` is absent, which is `make check` and CI, it mounts nothing. Tests build a temporary `dist` and point the module at it through its path argument.
- The path is written once, as a constant relative to the repo root. When the app is deployed, brief 4b decides how `dist` reaches the Lambda.

### Frontend: `dashboard/`

Dependencies in dependency order:

| Module | What it's for | Depends on |
|---|---|---|
| `types.ts` | One interface per `api_models.py` model the pages read, and the enums as string unions | — |
| `api.ts` | The one client: `get`, `post` and `put` over `fetch` with `credentials: 'same-origin'` and JSON. A non-2xx answer throws `ApiError(status, detail)`. A 401 also clears the signed-in handler, which sends the router to sign-in. A 403's `detail` is the app's message, shown as is. Each endpoint is one named function (`getQueue`, `startDispatch`, …), so each URL is written once | `types` |
| `session.tsx` | The signed-in handler in context from `GET /api/me`, `signIn` and `signOut`, and the `RequireHandler` route guard | `api` |
| `polling.ts` | `whileRunning(run)`: returns 2000 while the run is requested or running, else `false`. Every page that shows a run passes it as `refetchInterval` | `types` |
| `format.ts` | Dollars, times, durations and the labels for each place, decision, payment state and step kind | `types` |
| `components/` | `Page`, `Loading`, `ErrorNotice` (a 403 shows the app's sentence; any other error says what failed), `PlaceBadge`, `RunBanner` (a run's kind, status and route), `SourceLine` (a file's system, owner and review date), `StartRunForm` pieces | `format`, `types` |
| `pages/SignIn.tsx` | Email and password, the app's "Email or password is wrong." on a 401 | `session` |
| `pages/Queue.tsx` | The queue, the run banner, the worker state, and Start dispatch | `api`, `polling`, `components` |
| `pages/LatestDispatch.tsx` | The newest dispatch's claims, cost, time and summary | `api`, `polling`, `components` |
| `pages/Scoreboard.tsx` | The evaluations, newest first, and Start evaluation | `api`, `polling`, `components` |
| `pages/Evaluation.tsx` | One evaluation's claims beside the handlers' decisions | `api`, `polling`, `components` |
| `pages/Claim.tsx` | The claim page, composed from the panels below | `api`, `polling`, `components`, `claim/` |
| `claim/DecisionPanel.tsx` | The Decision record: decision, payout, section, reason, who and when, manual version, and the Calculation line by line | `types`, `format` |
| `claim/SignOff.tsx` | The sign-off button for a held Payment | `api`, `session` |
| `claim/StepList.tsx` | The latest attempt's steps, refusals and held Payments standing out | `types`, `format` |
| `claim/AttemptList.tsx` | Earlier attempts, one line each: how it ended and why, cost, time, and the `trace_id` in small print | `types`, `format` |
| `claim/ContextUsed.tsx` | `context_used` grouped by file, each with its source and what found it | `components` |
| `pages/Settings.tsx` | The approval limit, its change history, and a form to change it | `api`, `session` |
| `App.tsx`, `main.tsx` | Router, `QueryClientProvider`, `SessionProvider`, the nav (Queue, Latest dispatch, Scoreboard, Settings, sign out) | everything above |

Behaviours the brief pins down:

- **Queue:** the worker is offline when `worker.online` is false. The page then shows when it was last seen (or "never"), the command `insureco worker`, and a disabled Start button. When it is online it shows the route, `gateway` or `direct`. The claim-agent count is a number input bounded 1–25, matching `DispatchRequest`.
- **Scoreboard:** Start evaluation takes the set (A, B, security), tiny or whole, and 1–25 agents. Each row shows its measures and route and links to `/evaluations/:id`. The evaluation page marks a claim where `right` is false, with the mistake cost.
- **Claim:** sign-off appears only when the Payment is held, the claim isn't a copy, and `can_sign_off_over_limit` is true. A copy shows "copy of CLM-…" linking to the original and to its evaluation, and never offers sign-off. A handler who can't sign off over the limit doesn't see the button, but a 403 still shows the app's message wherever it is raised, for example from Settings.
- **Polling:** only the queue, latest dispatch, scoreboard, evaluation and claim pages poll, and only while their run is requested or running. A claim polls while its own `run_id` run or an attempt is open.
- **Routes:** `/` queue, `/sign-in`, `/dispatch`, `/scoreboard`, `/evaluations/:id`, `/claims/:id`, `/settings`.

### Checks

- `dashboard/package.json` scripts: `lint` (ESLint, flat config, `typescript-eslint`, react-hooks), `format:check` (Prettier), `typecheck` (`tsc --noEmit`), `test` (`vitest run --coverage`, v8, thresholds 80% for lines, branches, functions and statements), `build` (`tsc && vite build`), `dev`.
- `Makefile`: `check` adds `cd dashboard && npm ci && npm run lint && npm run format:check && npm run typecheck && npm run test`. `dev` adds Vite on 5173 and sets `APP_ORIGINS`. `dashboard/node_modules`, `dist` and `coverage` go in `.gitignore`.
- The pre-commit hook stays ruff and ty, since `docs/CODING-STANDARDS.md` names those.

## Phases

### Phase 1: Shell, serving and sign-in

Branch, Vite scaffold, ESLint, Prettier, vitest, `types.ts`, `api.ts`, `session.tsx`, `polling.ts`, `format.ts`, shared components, the router with the nav, the sign-in page, `dashboard.py` and its tests, the Makefile and CI changes.

- [x] `make check` is green with the dashboard's four checks in it, and from a clean clone `npm ci` works.
- [x] vitest: sign-in success, a wrong password's message, a 401 from any call sends the router to `/sign-in`, `RequireHandler` redirects when signed out, `whileRunning` returns 2000 for requested and running and `false` for finished, stopped and none.
- [x] pytest: with a temporary `dist`, `GET /` returns `index.html`, `GET /assets/x.js` returns the file, `GET /claims/CLM-1001` returns `index.html`, `GET /api/nope` and `GET /agent/nope` return JSON 404s, `GET /api/health` still answers, and with no `dist` the app builds and `/` is a 404.
- [x] After `npm run build`, `curl localhost:8000/` returns the page and `/api/health` returns `{"ok": true}`.

### Phase 2: The queue

- [x] vitest: loading, empty queue, an error, a 403's message, each place's badge, the offline worker (last seen, the command, Start disabled), the online worker with each route, the run banner for each status, Start sends the chosen count, the count refuses 0 and 26, a 409 from a start shows the app's message, and polling runs at 2 s while a run is requested or running and stops when it finishes.

### Phase 3: Latest dispatch, scoreboard, evaluation

- [x] vitest: each page's loading, empty (no dispatch yet, no evaluations), error and 403 states. The dispatch's claims, cost, time and summary when finished, and no summary before. The scoreboard's rows, measures and route, and a started evaluation's request body for each set, tiny and whole. The evaluation page's misses marked and its hits not.

### Phase 4: The claim page

- [x] vitest: loading, error, a 404's message, a decided claim's Decision record with each Calculation line, no Decision yet, a held Payment with sign-off for a handler who can and no button for one who can't, sign-off posts and refetches, a 403 on sign-off shows its message, the latest attempt's steps with refusals and held Payments marked, earlier attempts collapsed to one line each with their `trace_id`, "Context used" grouped by file with each source and no file listed twice, and a copy with its marking, both links and no sign-off.

### Phase 5: Settings and coverage

- [x] vitest: the limit and its changes, the change form (a value under a cent refused in the page, a 403 for a handler who can't sign off over the limit shows the app's message, success refreshes).
- [x] `npm run test` reports at least 80% on every measure, and `make check` is green.

### Phase 6: Live check

Run with Playwright from npm (the MCP server was not available), against a separate SQLite file, with claims put into each place by a script and no model calls, so it spent nothing. `uv run insureco seed` with `HANDLER_SEED_PASSWORD` set, `npm run build`, `make dev` on SQLite with `APP_ORIGINS` as above. One claim worked by `insureco work` or claims seeded into each place by a test fixture (the build session picks whichever is less work, and says which). The live check spends model money only if `insureco work` is used, and I report what it spent.

- [x] Sign in as a handler who can sign off over the limit. Walk every page: queue, latest dispatch, scoreboard, an evaluation, a claim of each kind, settings.
- [x] Sign off a held Payment, and see it become paid.
- [x] Change the approval limit, and see it in the history.
- [x] Add a second handler without the right with `insureco set-password`, sign in as them, and see a refused sign-off or limit change show the app's message.
- [x] Stop the worker and see the queue page's offline state, the command and the disabled Start. Start the worker and see it online with its route.

## Review and finish

After each phase a fresh subagent reviews the diff against `docs/CODING-STANDARDS.md` and the brief, as `docs/PROCESS.md` describes, and I fix what it would block the merge for. Then I tick the phase's boxes here, update `docs/STATUS.md` and commit. After phase 6 I review the whole branch against `main`, run `make check`, and report what was built, what the live check saw, what it spent, and what the reviews found. I ask before any `git push`.

## Not in this slice

Agent configuration versions, improvement rounds and their settings, a Stop button, rejecting a held payout, and branding beyond plain, readable CSS.
