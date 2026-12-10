"""What the app reads from data governance's files in context/: the plans, and the
claims manual's version. Each file is read once."""

from functools import cache
from pathlib import Path

import yaml

CONTEXT = Path(__file__).resolve().parents[2] / "context"
FRONT_MATTER = "---"


@cache
def plans() -> dict:
    """The plans and add-ons, and the benefits the deductible applies to."""
    return yaml.safe_load((CONTEXT / "plans.yaml").read_text(encoding="utf-8"))


@cache
def manual_version() -> str:
    """The version of the claims manual in force, from its front matter."""
    text = (CONTEXT / "claims_manual.md").read_text(encoding="utf-8")
    _, front_matter, _ = text.split(FRONT_MATTER, 2)
    return str(yaml.safe_load(front_matter)["version"])
