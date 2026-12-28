"""Channels by name. Loaded only when used."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from farm.models import Job

CHANNELS = {"email": "farm.notify.email", "sms": "farm.notify.sms", "log": "farm.notify.log"}


def notify(job: Job, text: str, config: dict[str, Any], outbox: list[str]) -> None:
    for name in config["channels"]:
        import_module(CHANNELS[name]).send(job, text, outbox)
