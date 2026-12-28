"""Discount rules. The config and saved jobs refer to them by function name."""

from __future__ import annotations

import sys
from typing import Any

from farm.models import Job


def bulk(job: Job, config: dict[str, Any]) -> int:
    return 10 if job.copies >= 10 else 0


def loyal(job: Job, config: dict[str, Any]) -> int:
    return 5 if job.customer in config["regulars"] else 0


def exists(name: str) -> bool:
    return name in ("bulk", "loyal")


def percent(name: str, job: Job, config: dict[str, Any]) -> int:
    if not exists(name):
        raise ValueError(f"unknown discount: {name}")
    return getattr(sys.modules[__name__], name)(job, config)
