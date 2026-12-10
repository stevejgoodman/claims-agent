"""Handlers' sessions: a random token in the `session` cookie, of which the app keeps
only the SHA-256. A session lasts 12 hours from sign-in and is never extended."""

import hashlib
import secrets
from datetime import timedelta

from fastapi import Request, Response
from sqlalchemy import Connection, RowMapping, delete, insert, select

from backend.database import handlers, now, sessions

SESSION_COOKIE = "session"
LASTS = timedelta(hours=12)
TOKEN_BYTES = 32
LOCAL_HOSTS = {"localhost", "127.0.0.1"}


def token_hash(token: str) -> str:
    """The SHA-256 of a session token, as stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: Connection, handler_id: str) -> str:
    """Open a session for a handler and return its token, clearing out expired
    sessions as it goes."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    started = now()
    db.execute(delete(sessions).where(sessions.c.expires_at <= started))
    db.execute(
        insert(sessions).values(
            token_hash=token_hash(token),
            handler_id=handler_id,
            created_at=started,
            expires_at=started + LASTS,
        )
    )
    return token


def handler_of(db: Connection, token: str) -> RowMapping | None:
    """Return the handler whose unexpired session has this token, if any, without
    their password's hash."""
    query = (
        select(
            *(c for c in handlers.c if c.name != "password_hash"),
            sessions.c.expires_at,
        )
        .join(sessions, sessions.c.handler_id == handlers.c.handler_id)
        .where(sessions.c.token_hash == token_hash(token))
    )
    row = db.execute(query).mappings().first()
    if row is None or row["expires_at"] <= now():
        return None
    return row


def close_session(db: Connection, token: str) -> None:
    """End the session with this token."""
    db.execute(delete(sessions).where(sessions.c.token_hash == token_hash(token)))


def cookie_options(request: Request) -> dict:
    """The session cookie's settings: Secure everywhere but on localhost."""
    return {
        "httponly": True,
        "samesite": "lax",
        "path": "/",
        "secure": request.url.hostname not in LOCAL_HOSTS,
    }


def set_cookie(response: Response, request: Request, token: str) -> None:
    """Put a session's token in the response's cookie."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(LASTS.total_seconds()),
        **cookie_options(request),
    )


def clear_cookie(response: Response, request: Request) -> None:
    """Tell the browser to drop the session cookie."""
    response.delete_cookie(SESSION_COOKIE, **cookie_options(request))
