"""InsureCo's payout rules, rule by rule."""

import pytest

from backend.money import cents
from backend.payout import Line, work_out_payout

LIMIT = 1000.0


def policy(plan: str = "premium", travelers: int = 1, add_ons=(), trip_cost=3000.0):
    return {
        "plan": plan,
        "travelers": [f"Traveler {n}" for n in range(travelers)],
        "add_ons": list(add_ons),
        "trip": {"trip_cost": trip_cost},
    }


def line(kind: str, amount: float, quantity: int = 1, nights: int = 0, hours=0.0):
    return Line.model_validate(
        {
            "description": kind.capitalize(),
            "amount": amount,
            "quantity": quantity,
            "kind": kind,
            "nights": nights,
            "hours": hours,
        }
    )


def payout(holder, benefit, *lines, paid_by_others=0.0, limit=LIMIT):
    return work_out_payout(holder, benefit, list(lines), paid_by_others, limit)


def test_an_item_is_capped_at_the_plans_per_item_limit_times_quantity():
    result = payout(policy(), "baggage", line("item", 900.0, quantity=2))
    assert [entry.amount for entry in result.lines] == [600.0, -50.0]
    assert result.total == 550.0


def test_electronics_plus_raises_the_per_item_limit():
    phone = line("electronics", 1100.0)
    assert payout(policy(), "baggage", phone).lines[0].amount == 300.0
    covered = payout(policy(add_ons=["electronics_plus"]), "baggage", phone)
    assert covered.lines[0].amount == 1100.0


def test_cash_is_capped_at_100_in_all():
    result = payout(policy(plan="first"), "baggage", line("cash", 80), line("cash", 70))
    assert [(e.description, e.amount) for e in result.lines] == [
        ("Cash, up to $100.00 in all", 100.0)
    ]


def test_a_hotel_is_capped_per_room_and_night():
    three = policy(travelers=3)
    result = payout(three, "trip_delay", line("hotel", 2000.0, nights=2))
    assert result.lines[0].amount == 350.0 * 2 * 2


def test_meals_without_receipts_are_paid_per_traveler_per_day():
    two = policy(travelers=2)
    result = payout(two, "trip_delay", line("meals_without_receipts", 500.0, hours=30))
    assert result.total == 35.0 * 2 * 2


def test_the_deductible_applies_only_to_its_benefits():
    assert payout(policy(), "baggage", line("expense", 200.0)).total == 150.0
    assert payout(policy(), "trip_delay", line("expense", 200.0)).total == 200.0


def test_the_benefit_maximum_caps_the_total():
    result = payout(policy(), "trip_delay", line("expense", 1000.0))
    assert result.lines[-1].description == "Less the amount over the maximum of $800.00"
    assert result.total == 800.0


def test_trip_cancellation_is_capped_at_the_trip_cost():
    cheap_trip = policy(trip_cost=1200.0)
    result = payout(cheap_trip, "trip_cancellation", line("expense", 2000.0))
    assert result.total == 1200.0


def test_nothing_is_left_to_pay_once_others_have_paid_more():
    result = payout(policy(), "trip_delay", line("expense", 100.0), paid_by_others=150)
    assert result.lines[-1].description == "Nothing is left to pay"
    assert result.total == 0.0


@pytest.mark.parametrize(("total", "needs"), [(1000.0, False), (1000.01, True)])
def test_needs_sign_off_is_over_the_limit_given(total, needs):
    result = payout(policy(plan="first"), "trip_cancellation", line("expense", total))
    assert result.needs_sign_off is needs


def test_cents_round_halves_up():
    assert cents(2.675) == 2.68
    assert cents(-0.005) == -0.01
