"""The errors the app answers with, each a plain sentence the model can read.

404 not found, 409 a conflict with where the claim stands, and 422 a request that
falls short, such as a decision record short of section 14 or an input missing.
"""

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MISSING = "missing"


def not_found(detail: str) -> HTTPException:
    """Something named in the path doesn't exist."""
    return HTTPException(404, detail)


def conflict(detail: str) -> HTTPException:
    """The request doesn't fit where the claim stands."""
    return HTTPException(409, detail)


def falls_short(detail: str) -> HTTPException:
    """The request is missing something it needs."""
    return HTTPException(422, detail)


def sentence(error: dict) -> str:
    """Say what one input was wrong with, such as "lines.0.nights is required."."""
    field = ".".join(str(part) for part in error["loc"][1:]) or "The request body"
    if error["type"] == MISSING:
        return f"{field} is required."
    return f"{field}: {error['msg']}."


async def unreadable(_: Request, error: Exception) -> JSONResponse:
    """Answer a request whose inputs don't fit with a 422 in plain sentences."""
    errors = error.errors() if isinstance(error, RequestValidationError) else []
    detail = " ".join(sentence(each) for each in errors)
    return JSONResponse(status_code=422, content={"detail": detail})
