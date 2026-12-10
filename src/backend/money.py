"""Amounts in US dollars: kept to the cent, and written as people read them."""

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def cents(amount: float) -> float:
    """Round an amount to the cent, halves up."""
    return float(Decimal(str(amount)).quantize(CENT, rounding=ROUND_HALF_UP))


def dollars(amount: float) -> str:
    """Write an amount like $1,250.00."""
    return f"${amount:,.2f}"
