"""farm <jobs file> <command> [job id] [value]"""

from __future__ import annotations

import sys

from farm import config as settings
from farm.gcode.layers import layer_usage
from farm.gcode.transform import raise_z
from farm.queue.states import change
from farm.reports.daily import daily
from farm.reports.export import export_csv
from farm.reports.invoice import invoice
from farm.store import jobs as store


def run(argv: list[str], config_path: str | None = None) -> str:
    path, command, *rest = argv
    jobs, config = store.load(path), settings.load(config_path)
    if command == "daily":
        return daily(jobs, config)
    if command == "export":
        return export_csv(jobs, config)
    job = next((j for j in jobs if j.id == rest[0]), None)
    if job is None:
        raise SystemExit(f"no job {rest[0]}")
    if command == "invoice":
        return invoice(job, config)
    if command == "layers":
        return "\n".join(f"{z:g} mm: {mm:g} mm" for z, mm in layer_usage(job.gcode))
    if command == "raise":
        job.gcode = raise_z(job.gcode, float(rest[1]))
    elif command in ("start", "finish", "fail"):
        change(job, {"start": "printing", "finish": "done", "fail": "failed"}[command])
    else:
        raise SystemExit(f"unknown command {command}")
    store.save(path, jobs)
    return f"{job.id} {job.status}"


if __name__ == "__main__":
    print(run(sys.argv[1:]))
