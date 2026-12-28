"""Filament per layer, for the layer chart and for colour changes."""

from __future__ import annotations

from farm.gcode.parser import MOVES, parse


def layer_usage(text: str) -> list[tuple[float, float]]:
    """(height, filament in mm) for each layer that prints something, lowest first."""
    usage: dict[float, float] = {}
    height = extruder = 0.0
    for command in parse(text):
        if command.code not in (*MOVES, "G92"):
            continue
        height = command.args.get("Z", height)
        position = command.args.get("E", extruder)
        if command.code in MOVES and position != extruder:
            key = round(height, 3)
            usage[key] = usage.get(key, 0.0) + position - extruder
        extruder = position
    return sorted((z, round(mm, 3)) for z, mm in usage.items() if mm > 0)
