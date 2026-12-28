"""What one job costs us, before discounts. Exact amounts in cents."""

from __future__ import annotations

from typing import Any

from farm.gcode.estimate import filament_mm, print_seconds
from farm.materials import CATALOG, grams
from farm.models import Job


def material_cents(job: Job) -> float:
    return grams(filament_mm(job.gcode), job.material) / 1000 * CATALOG[job.material].cents_per_kg * job.copies


def time_cents(job: Job, config: dict[str, Any]) -> float:
    return print_seconds(job.gcode) / 3600 * config["hour_cents"] * job.copies
