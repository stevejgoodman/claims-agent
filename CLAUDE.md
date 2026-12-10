# InsureCo claims platform

InsureCo Travel Insurance is a fictional insurer. This repo builds its claims platform: an app that is the system of record, handler pages, and a claim agent that decides claims. Phase 1 (a simple agent) is built; Phase 2, the agent's tools and data behind an AgentCore Gateway with the agent still running locally, is being built from the briefs in `docs/briefs/`.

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
