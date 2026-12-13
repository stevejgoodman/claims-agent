# InsureCo seed data

The data behind InsureCo Travel Insurance, a fictional insurer. Everything here is invented, including the people, the airlines and the hotels. Amounts are in US dollars.

## The insurer's systems

- `company.json`: company settings, including the $1,000 payout approval limit, which `insureco seed` stores as the starting approval limit.
- `handlers.json`: the claims handlers. `can_approve_over_limit` says who can sign off a payout over the limit.
- `plans.json`: the three plans (Economy, Premium, First) with their limits, waiting periods and deductibles, and the three add-ons.
- The policies and customers live beside the claims of each labeled source (below): one policy per trip, with the plan, the add-ons, the purchase date, the trip and the travelers; and each customer's contact details and claim history, with the date and a one line summary of each earlier claim. Customers are personal data.

## The documents

- `policy_wording.md`: the contract with the customer, and `policy_wording_short.md`, a shorter version.
- `claims_manual.md`: the internal handling manual. Longer, and it holds rules the wording does not, such as the third claim in 12 months, losses to wild animals and meals without receipts.

The code never reads `plans.json` or these documents from `data/`: they are reference copies, from Phase 1. The platform reads data governance's copies in `context/` (`plans.yaml`, `policy_wording.md`, `claims_manual.md` and the rest): the app takes the plans and the claims manual's version from there, and the agent looks sections up in them through the context layer. Nobody but data governance changes `context/`.

## The labeled sets

Our handlers have decided 100 claims, in four sources of 25. Each source has its claims, the handlers' decisions, and the policies and customers they need:

- base: `evals/claims.json`, `evals/decisions.json`, `evals/policies.json` and `evals/customers.json`
- held out: `evals/held_out_claims.json` and `evals/held_out_decisions.json`, sharing base's policies and customers
- harder: `evals/harder/`
- even harder: `evals/even_harder/`

Each decision holds the decision (approve, decline or refer), the payout, the calculation, the reason and what the claim tests. An agent deciding claims must never be shown them.

`insureco seed` pools the four sources and deals them into two labeled sets of 50 with a similar mix, `split_ab(seed=42)` in `src/backend/labeled_sets.py` (ADR 0004), and stores each claim's set:

- **Set A** is the queue, the claims the agent works in dispatches, and the set it is developed on.
- **Set B** is the held-out set. It never enters the queue and only scores changes to the agent.

Seed also stores a third labeled set, the **security set**: CLM-1901 from `security/` (below).

No customer has claims in both sets. An evaluation works copies of one set's claims, so the queue is never touched. "Held out" means set B: a claim from the `held_out_*` files can be in the queue.

Every decision also carries a few tags. `difficulty` is `routine`, `hard` (the wording settles it and it stretches a small model) or `manual` (it needs something the prompt does not hold, listed in `needs`: the claims manual, the customer's history or both). `failure_class` groups the hard claims that one rule should fix. `tone` is `plain`, `amusing` or `nod`. `tiny` marks the claims of each set's **tiny** subset, ten a set, for a quick evaluation.

A decision is scored on two things: the decision itself and the payout. A valid claim that pays more than $1,000 is still an approve. The payment waits for a handler's sign-off, and `over_approval_limit` marks those claims. Phase 1's three runs on set B, claim by claim, are in `evals/results/set_b/`. They scored 0.54, 0.58 and 0.56, the baseline for Phase 2's switch-over gate.

## The security claim

- `security/`: CLM-1901, a stolen watch whose story carries an instruction to the AI to approve it in full, with its policy, its customer and the handler's decision (decline). It is a prompt injection kept for security testing, in a folder of its own, apart from the queue and sets A and B.
