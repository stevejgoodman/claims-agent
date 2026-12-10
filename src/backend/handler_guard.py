"""The `/api` guard: a signed-in handler's session, and the Origin check that stands
in for CSRF tokens. The agent key never stands in for a handler."""

from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyCookie

from backend.api_models import Handler
from backend.dependencies import Database
from backend.environment import app_origins, deployed
from backend.errors import forbidden, unauthorized
from backend.sessions import SESSION_COOKIE, handler_of

NOT_SIGNED_IN = "Please sign in again."
WRONG_ORIGIN = "This request didn't come from InsureCo's claims pages."
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)


def allowed_origin(request: Request) -> bool:
    """Whether the request's Origin is the app's own: in APP_ORIGINS locally, or
    https:// and the request's Host when deployed."""
    origin = request.headers.get("origin")
    if deployed():
        return origin == f"https://{request.headers.get('host')}"
    return origin in app_origins()


def same_origin(request: Request) -> None:
    """Refuse a request that changes something with a 403 unless it comes from the
    app's own origin."""
    if request.method in UNSAFE_METHODS and not allowed_origin(request):
        raise forbidden(WRONG_ORIGIN)


def signed_in_handler(
    db: Database, token: str | None = Security(session_cookie)
) -> Handler:
    """Return the handler whose session the request carries, or raise a 401."""
    handler = handler_of(db, token) if token else None
    if handler is None:
        raise unauthorized(NOT_SIGNED_IN)
    return Handler(**handler)


SignedIn = Annotated[Handler, Depends(signed_in_handler)]
