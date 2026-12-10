"""A value as the model reads it."""

import json
from typing import Any


def as_json(value: Any) -> str:
    """A value as indented JSON."""
    return json.dumps(value, indent=2, default=str)
