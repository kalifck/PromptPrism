"""For the accounting program."""

from __future__ import annotations

import csv
import io
from typing import Any

from farm.models import Job
from farm.money import money
from farm.quoting.cache import quote

COLUMNS = ("id", "customer", "status", "material", "copies", "total")


def export_csv(jobs: list[Job], config: dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for job in jobs:
        total = 0 if job.status == "failed" else quote(job, config).total_cents
        writer.writerow([job.id, job.customer, job.status, job.material, job.copies, money(total)])
    return out.getvalue()
