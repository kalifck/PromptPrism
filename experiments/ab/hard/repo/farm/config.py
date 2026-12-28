from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from farm.notify.registry import CHANNELS
from farm.quoting import discounts

DEFAULTS: dict[str, Any] = {
    "hour_cents": 150,
    "setup_cents": 300,
    "discounts": ["bulk", "loyal"],
    "channels": ["email", "sms"],
    "regulars": [],
}


def load(path: str | Path | None = None) -> dict[str, Any]:
    own = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    config = {**DEFAULTS, **own}
    for name in config["discounts"]:
        if not discounts.exists(name):
            raise ValueError(f"unknown discount: {name}")
    for name in config["channels"]:
        if name not in CHANNELS:
            raise ValueError(f"unknown channel: {name}")
    return config
