from importlib.util import find_spec
import json
from pathlib import Path

import pytest

from farm import api, config
from farm.models import Job
from farm.notify.registry import notify
from farm.reports.daily import daily


def test_channel_is_gone():
    assert find_spec("farm.notify.sms") is None
    assert api.settings(config.load())["channels"] == ["email"]
    assert "sms" not in Path("config/farm.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(("channels", "sent"), [(["email", "sms"], 1), (["sms"], 0), (["sms", "log"], 1)])
def test_old_config_files_still_work(tmp_path, channels, sent):
    path = tmp_path / "farm.json"
    path.write_text(json.dumps({"channels": channels}))
    outbox: list[str] = []
    notify(Job("1", "Ann", "", phone="555"), "Ready", config.load(path), outbox)
    assert len(outbox) == sent and not any("sms" in line for line in outbox)


def test_typos_are_still_errors(tmp_path):
    path = tmp_path / "farm.json"
    path.write_text('{"channels": ["emial"]}')
    with pytest.raises(ValueError):
        config.load(path)


def test_daily_page_is_unchanged():
    page = daily([Job("1", "The Very Long Customer Name Ltd", "")], config.load())
    assert page.splitlines()[0] == "1 queued: The Very Long Cus..."
