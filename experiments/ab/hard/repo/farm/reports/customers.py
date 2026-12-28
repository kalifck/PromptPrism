from __future__ import annotations

from typing import Any

from farm.models import Job
from farm.quoting.cache import quote


def open_balance(jobs: list[Job], customer: str, config: dict[str, Any]) -> int:
    """Cents of work this customer has ordered and not received yet."""
    waiting = [j for j in jobs if j.customer == customer and j.status != "done" and j.status != "failed"]
    return sum(quote(j, config).total_cents for j in waiting)
