"""What claims manual section 14 asks of a decision record.

A record that falls short is refused with a 422 whose message names section 14 and
what's missing: first the checks on the request alone, then the Calculation an
approval's payout must be.
"""

from fastapi import HTTPException
from sqlalchemy import RowMapping

from backend.enums import DecisionKind
from backend.errors import falls_short
from backend.models import DecisionRequest
from backend.money import cents, dollars

SECTION_14 = "Claims manual section 14: {missing}."
NO_REASON = "a decision record needs a reason in plain language"
NO_SECTION = "a decision record needs the section relied on"
NO_MAKER = "a decision record needs who or what made the decision"
NOTHING_APPROVED = "an approval needs a payout above zero"
SOMETHING_PAID = "a decline or a referral has a payout of zero"
NO_CALCULATION = (
    "an approval needs the Calculation of its payout in this attempt. Work it out "
    "with calculate_payout"
)
NOT_THE_CALCULATION = "an approval's payout must be its Calculation's total of {total}"


def short_of_section_14(missing: str) -> HTTPException:
    """Refuse a decision record, saying what section 14 finds missing."""
    return falls_short(SECTION_14.format(missing=missing))


def check_request(request: DecisionRequest) -> None:
    """Refuse a request that leaves out what section 14 asks of every record."""
    for text, missing in (
        (request.reason, NO_REASON),
        (request.section, NO_SECTION),
        (request.decided_by, NO_MAKER),
    ):
        if not text.strip():
            raise short_of_section_14(missing)
    approval = request.decision == DecisionKind.APPROVE
    if approval and request.payout <= 0:
        raise short_of_section_14(NOTHING_APPROVED)
    if not approval and request.payout != 0:
        raise short_of_section_14(SOMETHING_PAID)


def check_calculation(payout: float, calculation: RowMapping | None) -> RowMapping:
    """Return an approval's Calculation, refusing one with none or another total."""
    if calculation is None:
        raise short_of_section_14(NO_CALCULATION)
    if cents(payout) != calculation["total"]:
        total = dollars(calculation["total"])
        raise short_of_section_14(NOT_THE_CALCULATION.format(total=total))
    return calculation
