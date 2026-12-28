"""Save finished orders as JSON lines and load them again."""

from __future__ import annotations

from dataclasses import asdict
import json

from shop.models import Item, Order


def dump_orders(orders: list[Order]) -> str:
    return "".join(json.dumps(asdict(o)) + "\n" for o in orders)


def load_orders(text: str) -> list[Order]:
    orders = []
    for line in text.splitlines():
        raw = json.loads(line)
        items = [Item(**i) for i in raw["items"]]
        orders.append(Order(raw["id"], items, raw["region"], raw["coupon"]))
    return orders
