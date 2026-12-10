"""The errors the app answers with, each a plain sentence the model can read.

404 not found, 409 a conflict with where the claim stands, and 422 a request that
falls short, such as a decision record short of section 14.
"""

from fastapi import HTTPException


def not_found(detail: str) -> HTTPException:
    """Something named in the path doesn't exist."""
    return HTTPException(404, detail)


def conflict(detail: str) -> HTTPException:
    """The request doesn't fit where the claim stands."""
    return HTTPException(409, detail)


def falls_short(detail: str) -> HTTPException:
    """The request is missing something it needs."""
    return HTTPException(422, detail)
