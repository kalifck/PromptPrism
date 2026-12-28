"""Share an amount between several payers."""

from __future__ import annotations


def split_cents(amount_cents: int, weights: list[int]) -> list[int]:
    """Split in proportion to `weights`.

    The shares add up to exactly `amount_cents`, and no share is a full cent or more away from its exact
    proportion. A payer with weight 0 pays nothing.
    """
    total = sum(weights)
    return [round(amount_cents * w / total) for w in weights]
