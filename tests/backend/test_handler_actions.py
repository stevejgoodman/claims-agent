"""What handlers do: sign off a held Payment and change the approval limit, which
only a handler who can sign off over the limit may do."""

import pytest
from sqlalchemy import insert, select

from backend.database import handlers, payments, setting_changes
from backend.enums import AttemptState, DecisionKind, PaymentState, Place
from backend.passwords import hash_password
from backend.places import place_of
from backend.settings import approval_limit
from tests.backend.builders import (
    add_attempt,
    add_decision,
    add_payment,
    hotel,
    payout_body,
)
from tests.backend.conftest import PASSWORD

CLAIM = "CLM-1001"
CANT = "sam.okafor@insureco.example"


def approve(seeded, claim_id: str, state: PaymentState) -> None:
    with seeded.begin() as db:
        attempt = add_attempt(db, claim_id, 1, AttemptState.DECIDED)
        add_decision(db, claim_id, attempt, DecisionKind.APPROVE, payout=1500.0)
        add_payment(db, claim_id, state, amount=1500.0)


def payment(seeded, claim_id: str = CLAIM) -> dict:
    with seeded.connect() as db:
        query = select(payments).where(payments.c.claim_id == claim_id)
        return dict(db.execute(query).mappings().one())


def sign_off(browser, claim_id: str = CLAIM):
    return browser.post(f"/api/claims/{claim_id}/sign-off")


def change_limit(browser, limit):
    return browser.put("/api/settings/approval-limit", json={"approval_limit": limit})


@pytest.fixture
def cant_sign_off(browser, seeded):
    """Sam Okafor, signed in, who can't sign off payouts over the limit."""
    with seeded.begin() as db:
        db.execute(
            insert(handlers).values(
                handler_id="HND-09",
                name="Sam Okafor",
                email=CANT,
                role="Claims Handler",
                can_sign_off_over_limit=False,
                password_hash=hash_password(PASSWORD),
            )
        )
    response = browser.post("/api/sign-in", json={"email": CANT, "password": PASSWORD})
    assert response.status_code == 200
    return browser


# --- Signing off ---


def test_signing_off_pays_a_held_payment(signed_in, seeded):
    approve(seeded, CLAIM, PaymentState.HELD)
    response = sign_off(signed_in)
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == PaymentState.PAID
    assert body["signed_off_by"] == "HND-01"
    stored = payment(seeded)
    assert stored["state"] == PaymentState.PAID
    assert stored["signed_off_by"] == "HND-01"
    assert stored["signed_off_at"] is not None
    assert stored["paid_at"] == stored["signed_off_at"]
    with seeded.connect() as db:
        assert place_of(db, CLAIM) == Place.DECIDED


@pytest.mark.parametrize("state", [PaymentState.PAID, PaymentState.PENDING])
def test_a_payment_that_isnt_held_cant_be_signed_off(signed_in, seeded, state):
    approve(seeded, CLAIM, state)
    before = payment(seeded)
    response = sign_off(signed_in)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Claim {CLAIM} has no payment waiting for sign-off."
    )
    assert payment(seeded) == before


def test_a_claim_with_no_payment_cant_be_signed_off(signed_in):
    assert sign_off(signed_in).status_code == 409


def test_a_payment_is_signed_off_once(signed_in, seeded):
    approve(seeded, CLAIM, PaymentState.HELD)
    assert sign_off(signed_in).status_code == 200
    first = payment(seeded)
    assert sign_off(signed_in).status_code == 409
    assert payment(seeded) == first


def test_an_evaluation_copy_cant_be_signed_off(signed_in, seeded, copy_of):
    copy_id = copy_of(CLAIM)
    approve(seeded, copy_id, PaymentState.HELD)
    response = sign_off(signed_in, copy_id)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"{copy_id} is an evaluation copy; nobody signs it off."
    )
    assert payment(seeded, copy_id)["state"] == PaymentState.HELD


def test_signing_off_an_unknown_claim_gets_a_404(signed_in):
    assert sign_off(signed_in, "CLM-0000").status_code == 404


# --- The approval limit ---


def test_changing_the_limit_appends_a_change(signed_in, seeded):
    response = change_limit(signed_in, 1250.555)
    assert response.status_code == 200
    body = response.json()
    assert body["approval_limit"] == 1250.56
    assert body["changes"][0]["value"] == 1250.56
    assert body["changes"][0]["changed_by_name"] == "Dana Whitfield"
    assert body["changes"][1] == {
        "value": 1000.0,
        "changed_by_name": None,
        "changed_at": body["changes"][1]["changed_at"],
    }
    with seeded.connect() as db:
        assert approval_limit(db) == 1250.56
        assert len(db.execute(select(setting_changes)).all()) == 2


def test_the_payout_rules_follow_the_new_limit(signed_in, client, queued, start):
    start(queued)
    body = payout_body(hotel(245.0, nights=1))
    before = client.post(f"/agent/claims/{queued}/payout", json=body).json()
    assert not before["needs_sign_off"]
    change_limit(signed_in, before["total"] - 1)
    after = client.post(f"/agent/claims/{queued}/payout", json=body).json()
    assert after["needs_sign_off"]


@pytest.mark.parametrize("limit", [0, -5, 0.004])
def test_a_limit_of_zero_or_less_gets_a_422(signed_in, limit):
    assert change_limit(signed_in, limit).status_code == 422


def test_reading_the_settings(signed_in):
    response = signed_in.get("/api/settings")
    assert response.status_code == 200
    assert response.json()["approval_limit"] == 1000.0


# --- A handler who can't sign off over the limit ---


def test_a_handler_who_cant_is_refused_a_sign_off(cant_sign_off, seeded):
    approve(seeded, CLAIM, PaymentState.HELD)
    response = sign_off(cant_sign_off)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only a handler who can sign off payouts over $1,000.00 can sign off a "
        "held payout. Sam Okafor can't."
    )
    assert payment(seeded)["state"] == PaymentState.HELD


def test_a_handler_who_cant_is_refused_a_limit_change(cant_sign_off, seeded):
    response = change_limit(cant_sign_off, 50)
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only a handler who can sign off payouts over $1,000.00 can change a "
        "setting. Sam Okafor can't."
    )
    with seeded.connect() as db:
        assert approval_limit(db) == 1000.0


def test_a_handler_who_cant_still_reads_the_settings(cant_sign_off):
    assert cant_sign_off.get("/api/settings").status_code == 200


def test_handler_actions_need_the_pages_origin(signed_in, seeded):
    approve(seeded, CLAIM, PaymentState.HELD)
    signed_in.headers.pop("Origin")
    assert sign_off(signed_in).status_code == 403
    assert change_limit(signed_in, 1200).status_code == 403
    assert payment(seeded)["state"] == PaymentState.HELD
