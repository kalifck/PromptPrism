"""Plain data passed between modules."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Item:
    sku: str
    quantity: int
    price_cents: int
    weight_kg: float = 0.0


@dataclass
class Order:
    id: str
    items: list[Item] = field(default_factory=list)
    region: str = "EU"
    coupon: str = ""
