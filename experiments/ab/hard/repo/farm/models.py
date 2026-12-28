"""Plain data shared by every part of the farm."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Job:
    id: str
    customer: str
    gcode: str
    material: str = "PLA"
    copies: int = 1
    status: str = "queued"
    printer: str = ""
    discount: str = ""  # use only this discount rule instead of the configured ones
    due: str = ""  # ISO date
    phone: str = ""


@dataclass(frozen=True)
class Printer:
    name: str
    size: tuple[float, float, float] = (220.0, 220.0, 250.0)
