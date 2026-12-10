"""The `/api` routers the handler pages call. `open_router` holds the only routes a
handler reaches without a session; every route on `router` needs one."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from backend import decisions, runs, settings
from backend.api_models import (
    ApprovalLimitRequest,
    DispatchRequest,
    EvaluationRequest,
    Handler,
    Health,
    Run,
    Settings,
    SignInRequest,
)
from backend.dependencies import Database
from backend.errors import answer, unauthorized
from backend.handler_guard import (
    SignedIn,
    over_limit_handler,
    same_origin,
    signed_in_handler,
)
from backend.models import Payment
from backend.run_reads import run_view
from backend.sessions import SESSION_COOKIE, clear_cookie, close_session, set_cookie
from backend.sign_in import WRONG, sign_in

SignsOff = Annotated[Handler, Depends(over_limit_handler("sign off a held payout"))]
ChangesASetting = Annotated[Handler, Depends(over_limit_handler("change a setting"))]

open_router = APIRouter(prefix="/api", dependencies=[Depends(same_origin)])
router = APIRouter(
    prefix="/api", dependencies=[Depends(same_origin), Depends(signed_in_handler)]
)


@open_router.get("/health", operation_id="health")
def health() -> Health:
    """Say the app is up."""
    return Health(ok=True)


@open_router.post("/sign-in", operation_id="sign_in", response_model=Handler)
def sign_in_route(
    body: SignInRequest, request: Request, response: Response, db: Database
) -> Handler | JSONResponse:
    """Sign a handler in with their email and password, setting the session cookie."""
    signed_in = sign_in(db, body.email, body.password)
    if signed_in is None:
        # Answered rather than raised, so the failure it counted is committed
        return answer(unauthorized(WRONG))
    handler, token = signed_in
    set_cookie(response, request, token)
    return Handler(**handler)


@open_router.post("/sign-out", operation_id="sign_out", status_code=204)
def sign_out(request: Request, response: Response, db: Database) -> None:
    """End the handler's session and drop its cookie."""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        close_session(db, token)
    clear_cookie(response, request)


@router.get("/me", operation_id="get_me")
def get_me(handler: SignedIn) -> Handler:
    """Get the signed-in handler, and whether they can sign off over the limit."""
    return handler


def start_run(db: Database, request_run: Callable[[], int]) -> Run | JSONResponse:
    """Stop stale runs, then request a run. A refusal is answered rather than
    raised, so the stale runs stay stopped."""
    runs.stop_stale(db)
    try:
        run_id = request_run()
    except HTTPException as refusal:
        return answer(refusal)
    return run_view(db, run_id)


@router.post(
    "/dispatches", operation_id="start_dispatch", status_code=202, response_model=Run
)
def start_dispatch(
    body: DispatchRequest, handler: SignedIn, db: Database
) -> Run | JSONResponse:
    """Request a dispatch of the queue's waiting and in-progress claims."""
    return start_run(
        db, lambda: runs.request_dispatch(db, handler.handler_id, body.claim_agents)
    )


@router.post(
    "/evaluations", operation_id="start_evaluation", status_code=202, response_model=Run
)
def start_evaluation(
    body: EvaluationRequest, handler: SignedIn, db: Database
) -> Run | JSONResponse:
    """Request an evaluation of a labeled set, whole or its tiny claims."""
    return start_run(
        db,
        lambda: runs.request_evaluation(
            db, handler.handler_id, body.labeled_set, body.tiny, body.claim_agents
        ),
    )


@router.post("/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, handler: SignsOff, db: Database) -> Payment:
    """Sign off a held Payment, which pays it at once."""
    return decisions.sign_off(db, claim_id, handler.handler_id)


@router.get("/settings", operation_id="get_settings")
def get_settings(db: Database) -> Settings:
    """Get the approval limit, who changed it and when, and its changes."""
    return settings.settings_view(db)


@router.put("/settings/approval-limit", operation_id="change_approval_limit")
def change_approval_limit(
    body: ApprovalLimitRequest, handler: ChangesASetting, db: Database
) -> Settings:
    """Change the approval limit, recording who changed it and when."""
    settings.change(
        db, settings.APPROVAL_LIMIT, body.approval_limit, handler.handler_id
    )
    return settings.settings_view(db)
