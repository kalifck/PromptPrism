"""The printed size: does it fit on the bed?"""

from __future__ import annotations

from farm.gcode.parser import MOVES, parse
from farm.models import Printer


def printed_box(text: str) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    """Lowest and highest corner over all extruding moves, or None if nothing is printed."""
    at = {"X": 0.0, "Y": 0.0, "Z": 0.0, "E": 0.0}
    points: list[tuple[float, float, float]] = []
    for command in parse(text):
        if command.code not in (*MOVES, "G92"):
            continue
        target = {axis: command.args.get(axis, at[axis]) for axis in at}
        if command.code in MOVES and target["E"] > at["E"]:
            points += [(p["X"], p["Y"], p["Z"]) for p in (at, target)]
        at = target
    if not points:
        return None
    xs, ys, zs = zip(*points, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def fits(text: str, printer: Printer) -> bool:
    box = printed_box(text)
    if box is None:
        return True
    low, high = box
    return all(v >= 0 for v in low) and all(v <= limit for v, limit in zip(high, printer.size, strict=True))
