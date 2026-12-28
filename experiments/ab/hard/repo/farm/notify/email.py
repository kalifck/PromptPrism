from __future__ import annotations

from farm.models import Job


def send(job: Job, text: str, outbox: list[str]) -> None:
    outbox.append(f"email to {job.customer}: Job {job.id}. {text}")
