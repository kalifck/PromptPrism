from __future__ import annotations

from farm.gcode.bounds import fits
from farm.gcode.estimate import print_seconds
from farm.models import Job, Printer
from farm.queue.priority import in_order


def free_printers(jobs: list[Job], printers: list[Printer]) -> list[Printer]:
    busy = {job.printer for job in jobs if job.status not in ("done", "failed")}
    return [p for p in printers if p.name not in busy]


def plan(jobs: list[Job], printers: list[Printer]) -> dict[str, str]:
    """Job id to printer name for the jobs that can start now."""
    free, starts = free_printers(jobs, printers), {}
    for job in in_order([j for j in jobs if j.status == "queued"]):
        printer = next((p for p in free if fits(job.gcode, p)), None)
        if printer:
            starts[job.id] = printer.name
            free.remove(printer)
    return starts


def seconds_left(jobs: list[Job]) -> float:
    return sum(print_seconds(j.gcode) * j.copies for j in jobs if j.status not in ("done", "failed"))
