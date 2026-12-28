"""Prices and shipping. Money is integer cents."""

from __future__ import annotations

from shop.models import Item

TAX_PERCENT = {"EU": 20, "US": 8}


def net_total(items: list[Item]) -> int:
    """Price of all items before tax and shipping."""
    return sum(i.quantity * i.price_cents for i in items)


def tax(amount_cents: int, region: str) -> int:
    return round(amount_cents * TAX_PERCENT[region] / 100)


def shipping(weight_kg: float) -> int:
    """5.00 up to 2 kg, then 1.50 for every started kilogram above that."""
    if weight_kg <= 2:
        return 500
    extra = weight_kg - 2
    return 500 + 150 * int(-(-extra // 1))
