"""The settings that differ per person and must never be committed.

They live in ``infra/local.json``, which is git-ignored. ``local.example.json``
shows its shape. Without ``CDK_DEFAULT_ACCOUNT`` (``make check`` and CI) the
example's placeholders are used, so synth needs no real account.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
LOCAL_FILE = HERE / "local.json"
EXAMPLE_FILE = HERE / "local.example.json"


class LocalConfigError(Exception):
    """The local settings are missing or are for another account."""


@dataclass(frozen=True)
class Config:
    account: str
    budget_email: str
    vpc_id: str
    availability_zones: tuple[str, ...]
    subnet_ids: tuple[str, ...]


def _read(path: Path) -> Config:
    raw = json.loads(path.read_text())
    return Config(
        account=raw["account"],
        budget_email=raw["budget_email"],
        vpc_id=raw["vpc_id"],
        availability_zones=tuple(raw["availability_zones"]),
        subnet_ids=tuple(raw["subnet_ids"]),
    )


def _hint(account: str) -> str:
    return f"…{account[-4:]}"


def load(
    account: str | None = None,
    local_file: Path = LOCAL_FILE,
    example_file: Path = EXAMPLE_FILE,
) -> Config:
    """Return the settings for ``account``, or the example's when it is empty."""
    if account is None:
        account = os.environ.get("CDK_DEFAULT_ACCOUNT")
    if not account:
        return _read(example_file)
    if not local_file.exists():
        raise LocalConfigError(
            f"No {local_file.name} for account {_hint(account)}. "
            f"Copy {example_file.name} to {local_file.name} and fill it in."
        )
    config = _read(local_file)
    if config.account != account:
        raise LocalConfigError(
            f"{local_file.name} is for account {_hint(config.account)} "
            f"but the credentials are for {_hint(account)}."
        )
    return config
