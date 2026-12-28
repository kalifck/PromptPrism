from __future__ import annotations

from typing import Any

from farm.durations import duration_text
from farm.models import Job
from farm.money import money
from farm.notify.sms import shorten
from farm.queue.planner import seconds_left
from farm.quoting.cache import quote


def daily(jobs: list[Job], config: dict[str, Any]) -> str:
    """The page the operator reads in the morning."""
    lines = [f"{job.id} {job.status}: {shorten(job.customer, 20)}" for job in jobs]
    value = sum(quote(job, config).total_cents for job in jobs if job.status != "failed")
    return "\n".join([*lines, f"Work left: {duration_text(seconds_left(jobs))}", f"Order value: {money(value)}"])
