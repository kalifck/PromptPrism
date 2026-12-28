"""Daily summary for the shop owner."""

from __future__ import annotations

from shop import pricing
from shop.models import Order


def summary(orders: list[Order]) -> str:
    lines = [f"{o.id}: {pricing.net_total(o.items) / 100:.2f} ({o.region})" for o in orders]
    revenue = sum(pricing.net_total(o.items) for o in orders)
    return "\n".join([*lines, f"revenue {revenue / 100:.2f}"])
