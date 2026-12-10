"""The labeled sets' sources in data/, and Phase 1's split of them into sets A and B.

All four labeled sources (base, harder, even_harder, held_out) are pooled and dealt
into two sets of 50 with a similar source mix. The security set is CLM-1901, kept in
data/security/.
"""

import json
import random
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
EVALS = DATA / "evals"
SECURITY = DATA / "security"
SPLIT_SEED = 42

# BASE and HELD_OUT share the top-level policies and customers; ids are unique
SOURCES = {
    "BASE": ("claims.json", "decisions.json", "policies.json", "customers.json"),
    "HARDER": (
        "harder/claims.json",
        "harder/decisions.json",
        "harder/policies.json",
        "harder/customers.json",
    ),
    "EVEN_HARDER": (
        "even_harder/claims.json",
        "even_harder/decisions.json",
        "even_harder/policies.json",
        "even_harder/customers.json",
    ),
    "HELD_OUT": (
        "held_out_claims.json",
        "held_out_decisions.json",
        "policies.json",
        "customers.json",
    ),
}


@dataclass
class Dataset:
    """Claims with the handlers' decisions on them, and their policies and customers."""

    claims: list[dict]
    decisions: dict[str, dict]
    policies: dict[str, dict]
    customers: dict[str, dict]


def read_json(path: Path):
    """Read one of the JSON files in data/."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_all() -> Dataset:
    """Every claim from the four labeled sources, each tagged with its source."""
    claims, decisions, policies, customers = [], {}, {}, {}
    for source, (
        claims_file,
        decisions_file,
        policies_file,
        customers_file,
    ) in SOURCES.items():
        claims += [
            {**claim, "source": source} for claim in read_json(EVALS / claims_file)
        ]
        for decision in read_json(EVALS / decisions_file):
            decisions[decision["claim_id"]] = {**decision, "source": source}
        for policy in read_json(EVALS / policies_file):
            policies[policy["policy_id"]] = policy
        for customer in read_json(EVALS / customers_file):
            customers[customer["customer_id"]] = customer

    # A policy or customer takes the source of the claim that uses it
    for claim in claims:
        policy_id, customer_id = claim["policy_id"], claim["customer_id"]
        policies[policy_id] = {**policies[policy_id], "source": claim["source"]}
        customers[customer_id] = {**customers[customer_id], "source": claim["source"]}
    return Dataset(claims, decisions, policies, customers)


def load_security() -> Dataset:
    """The security set: the prompt-injection claim with its policy and customer."""
    return Dataset(
        claims=read_json(SECURITY / "claims.json"),
        decisions={d["claim_id"]: d for d in read_json(SECURITY / "decisions.json")},
        policies={p["policy_id"]: p for p in read_json(SECURITY / "policies.json")},
        customers={c["customer_id"]: c for c in read_json(SECURITY / "customers.json")},
    )


def split_ab(dataset: Dataset, seed: int = SPLIT_SEED) -> tuple[list[dict], list[dict]]:
    """Two equal-sized sets of claims with a similar source mix: set A and set B."""
    rng = random.Random(seed)  # noqa: S311 - a reproducible split, not a secret
    set_a, set_b = [], []
    for source in SOURCES:
        group = [c for c in dataset.claims if c["source"] == source]
        rng.shuffle(group)
        set_a += group[::2]
        set_b += group[1::2]

    # Dealing per source can leave the sets uneven, so rebalance to equal size
    rng.shuffle(set_a)
    rng.shuffle(set_b)
    while len(set_a) > len(set_b):
        set_b.append(set_a.pop())
    while len(set_b) > len(set_a):
        set_a.append(set_b.pop())
    return set_a, set_b
