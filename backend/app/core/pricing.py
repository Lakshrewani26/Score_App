from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

# Authoritative pricing constants for Score App
MARGIN_RATE = Decimal("0.14")
MRP_MULTIPLIER = Decimal("1.14")
CURRENCY_QUANTIZE = Decimal("0.01")


def calculate_mrp(list_price: Decimal | int | float | str | None) -> Decimal | None:
    """
    Authoritative pricing rule:
    List Price = Original / base catalogue price.
    MRP = List Price * 1.14 (14% margin over List Price), rounded to 2 decimal places using ROUND_HALF_UP.

    Examples:
    - 100.00 -> 114.00
    - 200.00 -> 228.00
    - 500.00 -> 570.00
    - 1,000.00 -> 1,140.00
    - 1,250.00 -> 1,425.00
    - 2,500.00 -> 2,850.00
    """
    if list_price is None:
        return None
    d_lp = Decimal(str(list_price))
    if d_lp < Decimal("0.00"):
        raise ValueError("List Price cannot be negative")
    return (d_lp * MRP_MULTIPLIER).quantize(CURRENCY_QUANTIZE, rounding=ROUND_HALF_UP)


def is_mrp_consistent(
    list_price: Decimal | int | float | str | None,
    mrp: Decimal | int | float | str | None,
    tolerance: Decimal = Decimal("0.01"),
) -> bool:
    """
    Validates whether the provided MRP is consistent with List Price * 1.14 within tolerance.
    """
    if list_price is None:
        return True
    expected_mrp = calculate_mrp(list_price)
    if mrp is None or expected_mrp is None:
        return False
    d_mrp = Decimal(str(mrp))
    return abs(d_mrp - expected_mrp) <= tolerance
