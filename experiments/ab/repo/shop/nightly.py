"""Nightly freight estimate for the warehouse."""

from __future__ import annotations

import shop.pricing as p
from shop.archive import load_orders


def freight_plan(archive_text: str) -> dict[str, int]:
    plan = {}
    for order in load_orders(archive_text):
        kilos = sum(i.quantity * i.weight_kg for i in order.items)
        plan[order.id] = 0 if p.net_total(order.items) >= 10_000 else p.shipping(kilos)
    return plan
