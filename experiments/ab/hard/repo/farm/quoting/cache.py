"""Reading G-code is slow, so quotes are remembered while the program runs."""

from __future__ import annotations

from typing import Any

from farm.models import Job
from farm.quoting.quote import Quote, build

_known: dict[tuple[Any, ...], Quote] = {}


def quote(job: Job, config: dict[str, Any]) -> Quote:
    key = (
        job.gcode, job.material, job.copies, job.customer, job.discount,
        config["hour_cents"], config["setup_cents"], tuple(config["discounts"]), tuple(config["regulars"]),
    )
    if key not in _known:
        _known[key] = build(job, config)
    return _known[key]
