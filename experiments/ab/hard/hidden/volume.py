import json

from farm import api, config
from farm.models import Job
from farm.quoting import discounts
from farm.quoting.quote import build
from farm.reports.invoice import invoice
from farm.store import jobs as store

GCODE = "G1 X6000 E9000 F600\n"


def test_new_name_everywhere():
    settings = config.load()
    assert "volume" in settings["discounts"] and "bulk" not in settings["discounts"]
    assert not hasattr(discounts, "bulk")
    text = invoice(Job("1", "Ann", GCODE, copies=10), settings)
    assert "Discount volume" in text and "bulk" not in text


def test_old_config_files(tmp_path):
    path = tmp_path / "farm.json"
    path.write_text(json.dumps({"discounts": ["loyal", "bulk"]}))
    settings = config.load(path)
    assert api.settings(settings)["discounts"] == ["loyal", "volume"]
    assert "Discount volume" in invoice(Job("1", "Ann", GCODE, copies=10), settings)


def test_old_saved_jobs(tmp_path):
    path = tmp_path / "jobs"
    row = {"id": "1", "customer": "Ann", "gcode": GCODE, "material": "PLA", "copies": 10, "status": "queued", "discount": "bulk"}
    path.write_text(json.dumps(row) + "\n")
    labels = [label for label, _ in build(store.load(path)[0], config.load()).lines]
    assert labels[-1] == "Discount volume"


def test_new_name_can_be_saved(tmp_path):
    job = Job("1", "Ann", GCODE, copies=10, discount="volume")
    store.save(tmp_path / "jobs", [job])
    assert store.load(tmp_path / "jobs") == [job]
