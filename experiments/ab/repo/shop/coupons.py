"""Percentage coupons."""

from __future__ import annotations

COUPONS = {"WELCOME10": 10, "VIP25": 25}


def coupon_discount(amount_cents: int, code: str) -> int:
    """Cents to take off. Unknown codes give no discount."""
    return amount_cents * COUPONS.get(code, 0) // 100
