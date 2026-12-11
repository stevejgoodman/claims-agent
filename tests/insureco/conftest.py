import pytest


class FakeSecrets:
    """Secrets in memory, counting each secret's versions."""

    def __init__(self, names: list[str]) -> None:
        self.values: dict[str, str | None] = dict.fromkeys(names)
        self.versions: dict[str, int] = dict.fromkeys(names, 0)

    def read(self, name: str) -> str | None:
        return self.values[name]

    def write(self, name: str, value: str) -> None:
        self.values[name] = value
        self.versions[name] += 1


@pytest.fixture
def secrets():
    return FakeSecrets(
        [
            f"insureco-dev/database/insureco_{part}"
            for part in ("app", "agent", "memory")
        ]
    )
