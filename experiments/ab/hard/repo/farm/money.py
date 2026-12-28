"""Money is whole cents once rounded, and exact numbers before that."""

from __future__ import annotations

import math


def round_cents(amount: float) -> int:
    """Half a cent rounds up."""
    return math.floor(amount + 0.5)


def money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"
