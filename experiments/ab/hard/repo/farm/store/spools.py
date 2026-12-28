"""Grams left on each spool."""

from __future__ import annotations

import json
from pathlib import Path


def save(path: str | Path, spools: dict[str, float]) -> None:
    with Path(path).open("w", encoding="utf-8") as file:
        json.dump(spools, file, indent=2, sort_keys=True)


def load(path: str | Path) -> dict[str, float]:
    file = Path(path)
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def use(spools: dict[str, float], name: str, grams: float) -> dict[str, float]:
    if spools.get(name, 0) < grams:
        raise ValueError(f"not enough filament on {name}")
    return {**spools, name: spools[name] - grams}
