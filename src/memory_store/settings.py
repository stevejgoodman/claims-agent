"""The memory store's one set of settings: how it is indexed, whose notes are whose,
what a save holds and what a search answers with."""

from typing import Any

from pydantic import BaseModel

EMBEDDING_MODEL = "text-embedding-3-small"
DIMENSIONS = 1536
DISTANCE = "cosine"
TEXT_FIELD = "text"
RESULTS = 3
OPENAI_KEY = "OPENAI_API_KEY"


def index_config(embed: Any) -> dict[str, Any]:
    """The index both stores are built with, over the text of each memory."""
    return {
        "dims": DIMENSIONS,
        "embed": embed,
        "fields": [TEXT_FIELD],
        "distance_type": DISTANCE,
    }


def namespace(customer_id: str) -> tuple[str, str]:
    """Where a customer's memories are kept, and the only place a search for one of
    their claims looks (claims manual section 11)."""
    return ("customers", customer_id)


class Memory(BaseModel):
    """What is saved of a decided claim: the claim and its Decision, never the story
    or the documents."""

    claim_id: str
    customer_id: str
    summary: str
    benefit: str
    incident_date: str
    incident_location: str
    items: list[str]
    decision: str
    payout: float
    section: str
    reason: str

    def text(self) -> str:
        """The note a search reads: what the claim was and how it ended."""
        items = "; ".join(self.items) or "no items"
        return (
            f"Claim {self.claim_id}, {self.benefit}: {self.summary} "
            f"Incident on {self.incident_date} at {self.incident_location}. "
            f"Items: {items}. Decision: {self.decision}, payout "
            f"${self.payout:,.2f}, under {self.section}. {self.reason}"
        )


class Recalled(BaseModel):
    """What a search finds of an earlier claim."""

    claim_id: str
    text: str
    decision: str
    payout: float
