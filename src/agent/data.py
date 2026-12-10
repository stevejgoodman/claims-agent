"""Phase 1's knowledge for the agent's memory."""

from backend.labeled_sets import DATA, read_json


def load_knowledge() -> list[dict]:
    """The facts about items and events that the agent can look up in its memory."""
    return read_json(DATA / "knowledge.json")
