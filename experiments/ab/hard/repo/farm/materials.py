from __future__ import annotations

from dataclasses import dataclass
import math

FILAMENT_MM = 1.75


@dataclass(frozen=True)
class Material:
    grams_per_cm3: float
    cents_per_kg: int


CATALOG = {
    "PLA": Material(1.24, 2200),
    "PETG": Material(1.27, 2600),
    "ABS": Material(1.04, 2400),
    "TPU": Material(1.21, 4200),
}


def grams(length_mm: float, material: str) -> float:
    volume_mm3 = math.pi * (FILAMENT_MM / 2) ** 2 * length_mm
    return volume_mm3 / 1000 * CATALOG[material].grams_per_cm3
