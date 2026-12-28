"""Calculator used by support: python -m shop.cli <command> <csv file or number>"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
import sys

from shop.importer import read_items

COMMANDS = {
    "net": ("shop.pricing", "net_total", "items"),
    "shipping": ("shop.pricing", "shipping", "number"),
}


def run(command: str, argument: str) -> str:
    module, function, kind = COMMANDS[command]
    value = read_items(Path(argument).read_text(encoding="utf-8")) if kind == "items" else float(argument)
    return str(getattr(import_module(module), function)(value))


if __name__ == "__main__":
    print(run(sys.argv[1], sys.argv[2]))
