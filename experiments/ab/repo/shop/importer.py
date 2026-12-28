"""Read order lines from CSV text: sku,quantity,price_cents,weight_kg."""

from __future__ import annotations

import csv
import io

from shop.models import Item


def read_items(text: str) -> list[Item]:
    items = []
    for row in csv.DictReader(io.StringIO(text)):
        items.append(Item(row["sku"], int(row["quantity"]), int(row["price_cents"]), float(row["weight_kg"])))
    return items
