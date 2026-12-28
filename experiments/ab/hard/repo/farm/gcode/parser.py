"""Turn G-code text into commands."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import re

COMMENT = re.compile(r"\([^)]*\)|;.*|\*\d+\s*$")
WORD = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")
MOVES = ("G0", "G1")


@dataclass(frozen=True)
class Command:
    code: str
    args: dict[str, float]


def parse_line(line: str) -> Command | None:
    words = WORD.findall(COMMENT.sub("", line).upper())
    if words and words[0][0] == "N":  # line number
        words = words[1:]
    if not words:
        return None
    letter, number = words[0]
    return Command(f"{letter}{float(number):g}", {k: float(v) for k, v in words[1:]})


def parse(text: str) -> Iterator[Command]:
    for line in text.splitlines():
        command = parse_line(line)
        if command:
            yield command
