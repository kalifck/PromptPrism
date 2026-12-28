"""What the web page talks to. Requests and answers are plain dictionaries."""

from __future__ import annotations

from typing import Any

from farm.models import Job
from farm.money import round_cents
from farm.quoting.cache import quote


def add(jobs: list[Job], request: dict[str, Any]) -> dict[str, Any]:
    if any(job.id == request["id"] for job in jobs):
        return {"error": "this id is taken"}
    job = Job(
        request["id"], request["customer"], request["gcode"], request.get("material", "PLA"), int(request.get("copies", 1)),
        discount=request.get("discount", ""), due=request.get("due", ""), phone=request.get("phone", ""),
    )
    jobs.append(job)
    return {"id": job.id, "status": job.status}


def price(job: Job, config: dict[str, Any]) -> dict[str, Any]:
    result = quote(job, config)
    return {"lines": [{"label": label, "cents": round_cents(amount)} for label, amount in result.lines], "total_cents": result.total_cents}


def settings(config: dict[str, Any]) -> dict[str, Any]:
    return {"discounts": list(config["discounts"]), "channels": list(config["channels"])}
