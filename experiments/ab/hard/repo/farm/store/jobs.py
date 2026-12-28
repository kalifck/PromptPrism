from __future__ import annotations

import json
from pathlib import Path

from farm.models import Job


def save(path: str | Path, jobs: list[Job]) -> None:
    with Path(path).open("w", encoding="utf-8") as file:
        for job in jobs:
            row = {
                "id": job.id, "customer": job.customer, "gcode": job.gcode, "material": job.material, "copies": job.copies,
                "status": job.status, "printer": job.printer, "discount": job.discount, "due": job.due, "phone": job.phone,
            }
            file.write(json.dumps(row) + "\n")


def load(path: str | Path) -> list[Job]:
    jobs = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        raw = json.loads(line)
        jobs.append(Job(
            raw["id"], raw["customer"], raw["gcode"], raw["material"], raw["copies"], raw["status"],
            raw.get("printer", ""), raw.get("discount", ""), raw.get("due", ""), raw.get("phone", ""),
        ))
    return jobs
