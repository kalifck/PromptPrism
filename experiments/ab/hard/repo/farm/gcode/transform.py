"""Change a file without touching anything we do not understand."""

from __future__ import annotations

import re

from farm.gcode.parser import MOVES, parse_line

Z_WORD = re.compile(r"Z\s*([-+]?\d*\.?\d+)", re.IGNORECASE)


def raise_z(text: str, offset_mm: float) -> str:
    """Move the whole print up, for example for a thicker build plate."""
    out = []
    for line in text.splitlines():
        command = parse_line(line)
        if command and command.code in MOVES and "Z" in command.args:
            line = Z_WORD.sub(lambda m: f"Z{float(m[1]) + offset_mm:.4f}".rstrip("0").rstrip("."), line, count=1)
        out.append(line)
    return "\n".join(out) + "\n"
