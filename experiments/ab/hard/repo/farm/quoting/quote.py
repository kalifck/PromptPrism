from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from farm.models import Job
from farm.money import round_cents
from farm.quoting.discounts import percent
from farm.quoting.parts import material_cents, time_cents


@dataclass(frozen=True)
class Quote:
    lines: tuple[tuple[str, float], ...]  # label, exact cents
    total_cents: int


def build(job: Job, config: dict[str, Any]) -> Quote:
    lines = [
        ("Material", material_cents(job)),
        ("Machine time", time_cents(job, config)),
        ("Setup", float(config["setup_cents"])),
    ]
    base = sum(amount for _, amount in lines)
    for name in [job.discount] if job.discount else config["discounts"]:
        off = percent(name, job, config)
        if off:
            lines.append((f"Discount {name}", -base * off / 100))
    return Quote(tuple(lines), round_cents(sum(amount for _, amount in lines)))
