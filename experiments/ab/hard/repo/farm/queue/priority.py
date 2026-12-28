from __future__ import annotations

from farm.models import Job


def in_order(jobs: list[Job]) -> list[Job]:
    """Earliest due date first; jobs without one keep their order at the end."""
    return sorted(jobs, key=lambda job: job.due or "9999")
