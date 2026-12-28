"""How much filament and time a file needs."""

from __future__ import annotations

import math

from farm.gcode.parser import MOVES, parse

DEFAULT_FEED = 1500.0


def filament_mm(text: str) -> float:
    total = last = 0.0
    for command in parse(text):
        if "E" not in command.args:
            continue
        if command.code in MOVES:
            total += command.args["E"] - last
            last = command.args["E"]
        elif command.code == "G92":
            last = command.args["E"]
    return total


def print_seconds(text: str) -> float:
    at = {"X": 0.0, "Y": 0.0, "Z": 0.0, "E": 0.0}
    feed, seconds = DEFAULT_FEED, 0.0
    for command in parse(text):
        target = {axis: command.args.get(axis, at[axis]) for axis in at}
        if command.code in MOVES:
            feed = command.args.get("F", feed)
            distance = math.dist([at[a] for a in "XYZ"], [target[a] for a in "XYZ"])
            # A move without travel is a retraction: the extruder sets the time.
            seconds += (distance or abs(target["E"] - at["E"])) / feed * 60
        elif command.code != "G92":
            continue
        at = target
    return seconds
