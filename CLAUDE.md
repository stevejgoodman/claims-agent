# InsureCo claims platform

InsureCo Travel Insurance is a fictional insurer. This repo builds its claims platform: an app that is the system of record, handler pages, and a claim agent that decides claims. Phase 1 (a simple agent) is retired. Phase 2 is built from the briefs in `docs/briefs/` and deployed to `dev`: the app and the handler pages on a Lambda Function URL, the agent's tools behind an AgentCore Gateway, and the agent worker running on the laptop. Brief 6's checks ran on it and the agent works through the Gateway; the load of 25 claim agents at once is still untested. Phase 3 moves the agent to AgentCore Runtime.

## Where things run

- **The app** (`src/backend/`, FastAPI) serves `/agent`, `/api` and the handler pages (`dashboard/`). Locally it runs on uvicorn on port 8000 over SQLite. Deployed, it runs on Lambda behind a Function URL, on Aurora.
- **The agent worker** (`src/agent/`, LangGraph) always runs on the laptop. It takes runs from the app. Its tool calls and Payments go through the Gateway when `GATEWAY_URL` is set, and direct otherwise.
- **The infrastructure** (`infra/`, CDK in Python): the stacks `insureco-account`, `insureco-dev-data` and `insureco-dev-app`, with the `AIOps` SSO profile in us-east-1.

`make check` runs every check, and `make dev` runs everything locally when `.env` holds no pulled settings. `insureco env pull --env dev` points the worker at the deployed stack, and `insureco env clear` points it back at the local app. `docs/STATUS.md` has every command.

## Start here

Before you plan, build or change anything in the product, or answer questions about it, read each of these in full:

1. `docs/INTENT.md`: what the business needs (its own "Start here" list predates these file names; this list wins)
2. `docs/TECH-STACK.md`: the tech choices
3. `docs/CODING-STANDARDS.md`: how to write the code
4. `docs/PROCESS.md`: how to plan, build and check a slice
5. `GLOSSARY.md`: the domain's words, which the code uses too
6. `docs/STATUS.md`: what's built so far and how to run it

When building a slice, also read its brief in `docs/briefs/`, the briefs' `README.md`, and the ADRs the brief names in `docs/adr/`.

## Your role

The documents in `docs/` are InsureCo's requirements. The user directs the work and reviews your plans and builds; you plan, build and check as `docs/PROCESS.md` describes. Undercover ([ed-donner/undercover](https://github.com/ed-donner/undercover) at `week3day3-end`) inspired this project and is the reference implementation; follow it except where a brief or an ADR says otherwise.

Write your responses with ASD-STE100 Simplified Technical English.

<!-- OPENWIKI:START -->

## OpenWiki

@AGENTS.md

<!-- OPENWIKI:END -->
