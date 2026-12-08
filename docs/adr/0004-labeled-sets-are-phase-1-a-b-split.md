# The labeled sets are Phase 1's A/B split, not INTENT's queue and held-out files

INTENT describes the queue as the 25 claims in `data/evals/claims.json`, with `held_out_*` as the held-out set. Phase 2 instead keeps Phase 1's split: all four labeled sources (base, harder, even_harder, held_out) are pooled into 100 claims and dealt into **set A** and **set B**, 50 claims each, by `split_ab(seed=42)`. A third labeled set, the **security set**, holds CLM-1901. Set A is the queue and the development set. Set B is the held-out set and never enters the queue. We kept the split because Phase 1's eval results and gate are already measured on it, and 50 mixed-difficulty claims a set gives steadier scores than 25.

## Consequences

- `seed` runs the split once and stores each claim's set in the DB. Nothing recomputes it later.
- A claim from the `held_out_*` files can be in the queue. "Held-out" now means set B, not those files.
- Each set has 10 tiny claims, not INTENT's five.
- No customer has claims in both sets, so set B's customer records never show up beside queue claims.

Decided in [What does the backend's data model hold?](https://github.com/stevejgoodman/claims-agent/issues/14).
