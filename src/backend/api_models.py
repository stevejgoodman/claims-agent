"""The shapes the `/api` router takes and answers with, for the handler pages."""

from pydantic import BaseModel, Field


class Health(BaseModel):
    """The app is up."""

    ok: bool


class SignInRequest(BaseModel):
    """A handler's email and password."""

    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class Handler(BaseModel):
    """One of InsureCo's claims handlers."""

    handler_id: str
    name: str
    email: str
    role: str
    can_sign_off_over_limit: bool
