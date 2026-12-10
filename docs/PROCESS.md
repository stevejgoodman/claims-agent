# Process

How a build session plans, builds and checks one slice of the product. The slices are the briefs in `docs/briefs/`.

## Checks

`make check` runs every check, and every phase leaves it green:

- Python: ruff (lint and format check), ty, and pytest with coverage of at least 80%
- `cdk synth --strict`, once `infra/` exists
- The dashboard, once it exists: ESLint, Prettier, `tsc`, and vitest with coverage of at least 80%

The checks need no network and never read `.env`. The pre-commit hook runs ruff and ty on every commit. The `check` workflow runs `make check` on every pull request to `main`.

## Planning

When asked to plan a slice, as in "Please plan brief 1a":

1. Read the brief in full, and everything its "Read first" line names.
2. Write the plan to `docs/plans/PLAN_<brief>.md`, such as `docs/plans/PLAN_1a.md`. Write no code.
3. Start with the design: the modules, what each one is for, and how they depend on each other. Check it against `docs/CODING-STANDARDS.md` before writing the phases. Describe any model instructions by their goals, never as a list of steps.
4. Split the work into phases, usually 5 or 6, each building on the last. Give each phase success criteria you can verify yourself, as checkboxes: tests that pass, commands and their output, API calls and their responses, pages checked in the browser through the Playwright MCP server. The brief's live check is the last phase.
5. Where the brief leaves a choice open, make it in the plan and say why, so the user sees it at review.
6. Stop and wait until you are asked to build the plan.

## Building

When asked to build the plan, build every phase in order without stopping. For each phase:

1. Build it, with tests.
2. Check every success criterion and fix whatever fails.
3. Review the phase's changes, as below, and fix what the review finds.
4. Tick its criteria in the plan and update `docs/STATUS.md`.
5. Commit. If the hook fails, fix the problem and commit again.

When the last phase is done, review the whole branch against `main` the same way and fix what it finds. Then run `make check` and report: what was built, the live check's results and what it spent, what the reviews found and what you changed.

## Reviewing

Every code change gets a review before it's committed. The reviewer is a fresh subagent that didn't write the code. Give it `docs/CODING-STANDARDS.md`, the brief and the diff, and ask it to review as a strict senior engineer deciding whether to merge. It checks every standard, and in particular: one way to call each service, with each URL and name written once; modules that keep to their own job; the framework's own way of doing things over hand-rolled code; functions that do one job; tests that cover what the brief's "Done when" lines ask for. Fix everything it would block the merge for. If you disagree with a finding, say so in your report.

## Rules

- Work on the slice's own branch, `phase2-<brief>-…`, from `main`.
- Ask the user before any `git push`, and before anything that creates, changes or deletes AWS resources, including `cdk deploy`.
- Live checks use the real models and cost money: run only the ones the brief lists, and report what they spent.
- When a brief and the code disagree, or a brief and an ADR disagree, stop and ask.
