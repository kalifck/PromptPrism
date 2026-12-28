from __future__ import annotations

from farm.models import Job

NEXT = {
    "queued": ("printing",),
    "printing": ("done", "failed"),
    "failed": ("queued",),
    "done": (),
}


def change(job: Job, status: str) -> None:
    if status not in NEXT[job.status]:
        raise ValueError(f"job {job.id} cannot go from {job.status} to {status}")
    job.status = status
    if status == "queued":
        job.printer = ""
