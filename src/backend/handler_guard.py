"""The `/api` guard: a signed-in handler's session, and the Origin check that stands
in for CSRF tokens. The agent key never stands in for a handler."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyCookie
from sqlalchemy import Connection

from backend.api_models import Handler
from backend.dependencies import Database
from backend.environment import app_origins, deployed
from backend.errors import forbidden, unauthorized
from backend.money import dollars
from backend.sessions import SESSION_COOKIE, handler_of
from backend.settings import approval_limit

NOT_SIGNED_IN = "Please sign in again."
WRONG_ORIGIN = "This request didn't come from InsureCo's claims pages."
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NOT_OVER_LIMIT = (
    "Only a handler who can sign off payouts over {limit} can {action}. {name} can't."
)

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


def over_limit_handler(action: str) -> Callable[[Handler, Connection], Handler]:
    """The guard for an action only a handler who can sign off over the approval
    limit may take: it returns the signed-in handler, or raises a 403 naming the
    action, the limit and the handler."""

    def guard(handler: SignedIn, db: Database) -> Handler:
        if not handler.can_sign_off_over_limit:
            limit = dollars(approval_limit(db))
            refusal = NOT_OVER_LIMIT.format(
                limit=limit, action=action, name=handler.name
            )
            raise forbidden(refusal)
        return handler

    return guard
