"""Handlers' passwords: Argon2id with argon2-cffi's defaults, and the rule a new one
must meet."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

SHORTEST = 12
TOO_SHORT = f"A password needs at least {SHORTEST} characters."

hasher = PasswordHasher()


def check_rule(password: str) -> None:
    """Raise a ValueError saying why a new password won't do."""
    if len(password) < SHORTEST:
        raise ValueError(TOO_SHORT)


def hash_password(password: str) -> str:
    """Hash a password with the current defaults."""
    return hasher.hash(password)


# A hash no handler has, to check a password against when the email is unknown, so an
# unknown email takes as long as a wrong password
DUMMY_HASH = hasher.hash("nobody's password at all")


def verify(hashed: str | None, password: str) -> bool:
    """Whether a password matches a hash. With no hash, it is checked against the
    dummy and never matches."""
    try:
        matched = hasher.verify(hashed or DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return matched and hashed is not None


def needs_rehash(hashed: str) -> bool:
    """Whether a hash was made with other parameters than today's defaults."""
    return hasher.check_needs_rehash(hashed)
