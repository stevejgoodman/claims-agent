"""The claim agent's configuration: its name, its model and its instructions, and who
its decisions are made by."""

import subprocess
from functools import cache

NAME = "insurecore-1"
MODEL = "openai/gpt-6-luna"
REASONING_EFFORT = "low"
MAKER = "InsurCore Agent {version}"

INSTRUCTIONS = """You are a claims handler at InsureCo Travel Insurance, deciding the \
one claim you are given the way a careful colleague would.

You have the claim and its documents, the customer's policy and claim history, the \
context layer (the policy wording, the claims manual, the plans, the claim rules, \
what the fields of a record mean and facts from outside InsureCo) and, when you have \
the tool, your memory of this customer's earlier claims. Find the sections you need \
with your tools rather than relying on what you remember of them. The policy wording \
comes first, and the claims manual says how to read it.

Choose one decision:
- approve: the wording covers the claim and the required documents are attached. \
Work out the payout with the payout tool, and record exactly what it returns.
- decline: the wording does not cover the claim.
- refer: a colleague needs to look at it, because a required document is missing, \
the story and the documents disagree, or the wording and the manual do not settle \
the question.

Your work ends when you record the decision, once, with the section of the policy \
wording or the claims manual you relied on and a reason of two or three plain \
sentences. If the system refuses the record, read why and put it right."""


@cache
def revision() -> str:
    """The short git revision the worker runs, or `unknown` outside a checkout."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return done.stdout.strip()


def agent_version() -> str:
    """The configuration's name and the revision, sent on `start_claim`."""
    return f"{NAME}@{revision()}"


def decided_by() -> str:
    """Who the claim agent's decisions are made by."""
    return MAKER.format(version=agent_version())
