from __future__ import annotations

from typing import Any

from farm.models import Job
from farm.money import money, round_cents
from farm.quoting.cache import quote


def invoice(job: Job, config: dict[str, Any]) -> str:
    result = quote(job, config)
    lines = [f"Invoice {job.id} for {job.customer}"]
    lines += [f"{label}: {money(round_cents(amount))}" for label, amount in result.lines]
    return "\n".join([*lines, f"Total: {money(result.total_cents)}"])
