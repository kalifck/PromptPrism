from __future__ import annotations

from farm.models import Job

LIMIT = 40


def shorten(text: str, limit: int = LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def send(job: Job, text: str, outbox: list[str]) -> None:
    if job.phone:
        outbox.append(f"sms to {job.phone}: {shorten(f'{job.id}: {text}')}")
